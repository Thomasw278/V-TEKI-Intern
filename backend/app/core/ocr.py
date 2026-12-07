"""OCR untuk foto/scan dokumen dengan Tesseract.

Langkah:
1. Koreksi orientasi EXIF dan rotasi 90/180/270° (Tesseract OSD).
2. Normalisasi ukuran agar tinggi huruf cukup untuk dibaca (upscale bila kecil).
3. Peningkatan kontras, binarisasi Otsu (untuk deteksi kemiringan).
4. Koreksi kemiringan kecil (deskew ±7°) dengan profil proyeksi.
5. Versi asli dan versi berlatar rata (arsiran sel, bayangan foto dihilangkan) dibaca; yang lebih terbaca dipakai.
6. Garis tabel (deretan piksel gelap horizontal/vertikal yang panjang) diputihkan, karena Tesseract sering
   kehilangan huruf dan angka yang menempel pada garis sel.
7. Dua kali OCR (blok seragam psm 6 + teks tersebar psm 11) lalu digabung,
   sehingga teks di pojok, kotak terpisah, atau tabel tanpa garis tetap terbaca.
8. Setiap kata disimpan dengan koordinat + skor keyakinan Tesseract; salah baca satuan yang khas
   ("(m7)" untuk m³, "(6)" untuk %) dibetulkan.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
from dataclasses import dataclass, field

from .layout import Word

log = logging.getLogger(__name__)


@dataclass
class OcrResult:
    words: list[Word]
    width: int
    height: int
    image: object  # PIL.Image yang sudah dinormalisasi (dipakai pratinjau)
    mean_conf: float
    notes: list[str] = field(default_factory=list)
    rules: list[tuple[float, float, float]] = field(default_factory=list)  # garis sel vertikal (x, y0, y1)


_WIN_PATHS = (r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe")


def tesseract_path() -> str | None:
    """Lokasi program Tesseract: TESSERACT_CMD di .env, PATH, atau lokasi instalasi Windows yang umum."""
    cmd = os.environ.get("TESSERACT_CMD", "").strip()
    if cmd and os.path.exists(cmd):
        return cmd
    found = shutil.which("tesseract")
    if found:
        return found
    return next((p for p in _WIN_PATHS if os.path.exists(p)), None)


def available() -> bool:
    try:
        import pytesseract
    except ImportError:
        return False
    cmd = tesseract_path()
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    return cmd is not None


_LANG: str | None = None


def _lang() -> str:
    global _LANG
    if _LANG is None:
        import pytesseract

        try:
            langs = set(pytesseract.get_languages(config=""))
        except Exception:
            langs = {"eng"}
        _LANG = "+".join(x for x in ("ind", "eng") if x in langs) or "eng"
    return _LANG


def _otsu(gray) -> int:
    hist = gray.histogram()[:256]
    total = sum(hist)
    sum_all = sum(i * h for i, h in enumerate(hist))
    w_b = sum_b = 0.0
    best, thr = 0.0, 128
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b, m_f = sum_b / w_b, (sum_all - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best:
            best, thr = between, t
    return thr


def _skew_angle(binary) -> float:
    """Sudut kemiringan dengan memaksimalkan varians profil proyeksi horizontal."""
    try:
        import numpy as np
    except ImportError:
        return 0.0
    small = binary.copy()
    small.thumbnail((900, 900))
    best_angle, best_score = 0.0, -1.0
    for angle in [a / 2 for a in range(-14, 15)]:
        rot = small.rotate(angle, expand=False, fillcolor=255)
        arr = np.asarray(rot, dtype=np.uint8) < 128
        profile = arr.sum(axis=1).astype(float)
        score = float(((profile[1:] - profile[:-1]) ** 2).sum())
        if score > best_score:
            best_score, best_angle = score, angle
    return best_angle


def _flatten(gray):
    """Ratakan latar: sel tabel yang diarsir abu-abu dan bayangan/pencahayaan foto yang tidak rata menjadi putih.

    Warna kertas lokal diperkirakan dengan filter maksimum pada gambar yang diperkecil (huruf hilang, latar
    tersisa), lalu gambar asli dibagi dengan perkiraan itu.
    """
    try:
        import numpy as np
        from PIL import Image, ImageFilter
    except ImportError:
        return gray
    f = 8
    small = gray.resize((max(1, gray.width // f), max(1, gray.height // f)), resample=2)
    bg = small.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(1))
    bg = np.asarray(bg.resize(gray.size, resample=2), dtype=np.float32)
    a = np.asarray(gray, dtype=np.float32)
    out = np.clip(a / np.maximum(bg, 1) * 255.0, 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode="L")


_WORDLIKE = re.compile(r"^[A-Za-z]{3,}[.,:]?$|^\d[\d.,]*$")


def _orientation_score(gray) -> float:
    """Keterbacaan kasar satu orientasi: jumlah keyakinan kata yang berbentuk kata/angka wajar (gambar diperkecil)."""
    import pytesseract

    small = gray.resize((max(1, gray.width // 2), max(1, gray.height // 2)), resample=3)
    data = pytesseract.image_to_data(small, lang=_lang(), config="--oem 1 --psm 6", output_type=pytesseract.Output.DICT)
    total = 0.0
    for t, c in zip(data["text"], data["conf"]):
        try:
            c = float(c)
        except (TypeError, ValueError):
            continue
        if c > 50 and _WORDLIKE.match((t or "").strip()):
            total += c
    return total


def _prepare(img):
    """Gambar abu-abu yang sudah diputar, diluruskan, dan dibersihkan derau (LSTM Tesseract lebih akurat
    pada citra abu-abu dibanding citra hitam-putih keras)."""
    from PIL import ImageFilter, ImageOps

    notes: list[str] = []
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("L", "RGB"):
        img = img.convert("RGB")
    gray = img.convert("L")

    long_side = max(gray.size)
    if long_side < 2200:
        scale = 2400 / long_side
        gray = gray.resize((int(gray.width * scale), int(gray.height * scale)), resample=3)
    elif long_side > 4200:
        scale = 3400 / long_side
        gray = gray.resize((int(gray.width * scale), int(gray.height * scale)), resample=3)

    try:
        import pytesseract

        osd = pytesseract.image_to_osd(gray, config="--psm 0 -c min_characters_to_try=20")
        rot = int(next(x.split(":")[1] for x in osd.splitlines() if x.startswith("Rotate:")).strip())
        if rot:
            # OSD sering keliru (mis. 180°) pada halaman yang teksnya sedikit atau foto berbayang:
            # baca cepat kedua orientasi dan pakai yang lebih terbaca
            turned = gray.rotate(-rot, expand=True, fillcolor=255)
            if _orientation_score(turned) > _orientation_score(gray) * 1.15:
                gray = turned
                notes.append(f"Gambar diputar {rot}° sebelum dibaca.")
    except Exception:
        pass

    gray = ImageOps.autocontrast(gray.filter(ImageFilter.MedianFilter(3)), cutoff=1)
    thr = _otsu(gray)
    angle = _skew_angle(gray.point(lambda v: 255 if v > thr else 0, mode="L"))
    if abs(angle) >= 0.4:
        gray = gray.rotate(angle, expand=True, fillcolor=255, resample=3)
        notes.append(f"Kemiringan {angle:+.1f}° dikoreksi.")
    return gray, notes


def _long_runs(mask, length: int, axis: int):
    """True untuk piksel yang berada di dalam deretan True sepanjang ≥ length pada sumbu `axis`."""
    import numpy as np

    m = np.moveaxis(mask, axis, -1).astype(np.int32)
    n = m.shape[-1]
    if n < length:
        return np.zeros_like(mask, dtype=bool)
    zeros = np.zeros(m.shape[:-1] + (1,), dtype=np.int32)
    c = np.concatenate([zeros, np.cumsum(m, axis=-1)], axis=-1)
    full = (c[..., length:] - c[..., :-length]) == length          # jendela yang seluruhnya gelap, per titik awal
    wc = np.concatenate([zeros, np.cumsum(full, axis=-1, dtype=np.int32)], axis=-1)
    k = np.arange(n)
    lo = np.clip(k - length + 1, 0, n - length + 1)
    hi = np.clip(k + 1, 0, n - length + 1)
    return np.moveaxis((wc[..., hi] - wc[..., lo]) > 0, -1, axis)


def _line_masks(gray):
    import numpy as np

    a = np.asarray(gray, dtype=np.uint8)
    dark = a < min(_otsu(gray), 170)
    h, w = dark.shape
    # garis = deretan gelap yang panjang DAN tipis; huruf tebal yang menyatu karena buram itu panjang tetapi tebal
    # batas sel yang bertumpuk (dua kotak bersebelahan) atau garis 1,5 pt pada 300 dpi bisa setebal 6–9 px;
    # huruf tidak pernah setinggi syarat panjang di bawah, jadi toleransi tebal ini aman
    thin = max(6, round(max(h, w) / 280))
    horiz = _long_runs(dark, max(60, w // 14), 1)
    horiz &= ~_long_runs(horiz, thin + 1, 0)
    vert = _long_runs(dark, max(60, h // 18), 0)
    vert &= ~_long_runs(vert, thin + 1, 1)
    return a, horiz, vert


def vertical_rules(gray) -> list[tuple[float, float, float]]:
    """Garis sel vertikal pada gambar sebagai (x, y_atas, y_bawah).

    Garis ini dihapus sebelum OCR, tetapi posisinya tetap dipakai untuk memisahkan kolom: angka rata kanan
    dan teks rata kiri di sel sebelahnya sering hanya berjarak beberapa piksel.
    """
    try:
        import numpy as np
    except ImportError:
        return []
    _, _, vert = _line_masks(gray)
    cols = np.flatnonzero(vert.any(axis=0))
    if cols.size == 0:
        return []
    out = []
    groups = np.split(cols, np.flatnonzero(np.diff(cols) > 2) + 1)
    min_len = max(30, vert.shape[0] // 40)
    for g in groups:
        rows = np.flatnonzero(vert[:, g[0]:g[-1] + 1].any(axis=1))
        for run in np.split(rows, np.flatnonzero(np.diff(rows) > 3) + 1):
            if run.size and run[-1] - run[0] >= min_len:
                out.append((float(g.mean()), float(run[0]), float(run[-1])))
    return out


def remove_rules(gray):
    """Putihkan garis tabel: deretan gelap sepanjang ≥ 1/14 lebar (atau 1/18 tinggi) halaman yang tebalnya
    hanya beberapa piksel. Huruf tidak pernah sepanjang dan setipis itu."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return gray
    a, horiz, vert = _line_masks(gray)
    h, w = a.shape
    lines = horiz | vert
    if lines.sum() < 0.0005 * h * w:
        return gray
    # tepi garis yang anti-aliased ikut dibersihkan
    grown = lines.copy()
    grown[1:, :] |= lines[:-1, :]
    grown[:-1, :] |= lines[1:, :]
    grown[:, 1:] |= lines[:, :-1]
    grown[:, :-1] |= lines[:, 1:]
    out = a.copy()
    out[grown] = 255
    return Image.fromarray(out, mode="L")


# salah baca satuan yang khas: superskrip ³ → "7"/"?" dan tanda % → "6"/"96"
_UNIT_FIXES = [
    (re.compile(r"^\(m[37?2³]\)(\W*)$"), r"(m3)\1"),
    (re.compile(r"^m[7?]$"), "m3"),
    (re.compile(r"^\((?:6|96|%6|o/o)\)(\W*)$"), r"(%)\1"),
]


def _fix_units(t: str) -> str:
    for rx, rep in _UNIT_FIXES:
        if rx.match(t):
            return rx.sub(rep, t)
    return _fix_acronym(t)


# Istilah teknis dokumen sawit yang sering salah baca satu karakter. Koreksi hanya lewat pasangan karakter yang memang
# mirip bentuknya, jadi kata biasa tidak berubah: "COC" → "COD", "CP0" → "CPO", "T8S" → "TBS", "PK5" → "PKS".
_ACRONYMS = ("COD", "BOD", "TSS", "TBS", "CPO", "PKO", "PKS", "POME", "IPAL", "LWBP", "WBP", "NPK", "MOP", "KCL", "HSD",
             "LPG", "MFO", "PLN", "SNI", "FFB", "OER", "KER", "STDB", "ISPO", "RSPO")
_CONFUSE = {frozenset(p) for p in ("CD", "OD", "0D", "O0", "QO", "8B", "EB", "5S", "1I", "lI", "PF", "0C", "CG", "KX", "MN")}


def _fix_acronym(t: str) -> str:
    m = re.fullmatch(r"([(\[]?)([A-Za-z0-9]{3,4})([)\]:.,]?)", t)
    if not m or m.group(2).upper() in _ACRONYMS:
        return t
    core = m.group(2)
    if not core.isupper() and not any(ch.isdigit() for ch in core):
        return t  # kata biasa ("Coc", "pome") tidak disentuh; hanya token huruf kapital/campur angka
    for a in _ACRONYMS:
        if len(a) != len(core):
            continue
        diff = [(x, y) for x, y in zip(core, a) if x != y]
        if len(diff) == 1 and frozenset(diff[0]) in _CONFUSE:
            return m.group(1) + a + m.group(3)
    return t


def _run(img, psm: int) -> list[Word]:
    import pytesseract

    data = pytesseract.image_to_data(
        img, lang=_lang(), config=f"--oem 1 --psm {psm} -c preserve_interword_spaces=1",
        output_type=pytesseract.Output.DICT,
    )
    rows: list[tuple[tuple[int, int, int], Word]] = []
    for i, text in enumerate(data["text"]):
        t = (text or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1
        if not t or conf < 40 or not re.search(r"[0-9A-Za-z%]", t):
            continue
        alnum = sum(ch.isalnum() for ch in t)
        if alnum <= 1 and conf < 70 and t != "%":
            continue  # bintik / derau yang terbaca sebagai huruf tunggal
        t = _fix_units(t)
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        rows.append((key, Word(t, float(x), float(y), float(x + w), float(y + h), conf / 100)))
    # gabungkan angka yang terpecah: "8." + "000" → "8.000"
    out: list[Word] = []
    prev_key = None
    for key, w in rows:
        if out and key == prev_key:
            p = out[-1]
            if re.fullmatch(r"\d{1,3}[.,]", p.text) and re.fullmatch(r"\d{3}(?:[.,]\d+)?\W*", w.text) and w.x0 - p.x1 < w.h * 1.2:
                out[-1] = Word(p.text + w.text, p.x0, min(p.y0, w.y0), w.x1, max(p.y1, w.y1), min(p.conf, w.conf))
                continue
        out.append(w)
        prev_key = key
    return out


def _quality(ws: list[Word]) -> float:
    """Skor keterbacaan satu hasil OCR: jumlah keyakinan kata yang berisi ≥ 2 huruf/angka."""
    return sum(w.conf for w in ws if sum(ch.isalnum() for ch in w.text) >= 2)


def _mean(ws: list[Word]) -> float:
    return sum(w.conf for w in ws) / len(ws) if ws else 0.0


def _iou(a: Word, b: Word) -> float:
    ix = max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0))
    iy = max(0.0, min(a.y1, b.y1) - max(a.y0, b.y0))
    inter = ix * iy
    if inter <= 0:
        return 0.0
    ua = (a.x1 - a.x0) * (a.y1 - a.y0) + (b.x1 - b.x0) * (b.y1 - b.y0) - inter
    return inter / ua if ua > 0 else 0.0


def _covered(w: Word, others: list[Word]) -> bool:
    for o in others:
        ix = max(0.0, min(w.x1, o.x1) - max(w.x0, o.x0))
        iy = max(0.0, min(w.y1, o.y1) - max(w.y0, o.y0))
        small = min((w.x1 - w.x0) * (w.y1 - w.y0), (o.x1 - o.x0) * (o.y1 - o.y0)) or 1
        if ix * iy / small > 0.3:
            return True
    return False


def _fuse(passes: list[list[Word]]) -> list[Word]:
    """Gabungkan beberapa hasil OCR: di setiap posisi, ambil bacaan dengan keyakinan tertinggi."""
    pool = sorted((w for ws in passes for w in ws), key=lambda w: w.conf, reverse=True)
    out: list[Word] = []
    for w in pool:
        if not _covered(w, out):
            out.append(w)
    return out


def _drop_giants(words: list[Word]) -> tuple[list[Word], str]:
    """Buang huruf raksasa yang berdiri sendiri (watermark diagonal yang lolos pembersihan)."""
    if len(words) < 12:
        return words, ""
    hs = sorted(w.h for w in words)
    med = hs[len(hs) // 2]
    keep, gone = [], []
    for w in words:
        alnum = sum(ch.isalnum() for ch in w.text)
        if w.h > med * 3.2 and alnum <= 3 and not any(ch.isdigit() for ch in w.text):
            gone.append(w.text)
        else:
            keep.append(w)
    return keep, "".join(gone)[:30]


def _drop_specks(words: list[Word]) -> tuple[list[Word], int]:
    """Buang "kata" hasil bintik, tekstur kertas, atau bayangan foto: pendek dan berkeyakinan rendah, atau
    tingginya jauh di bawah tinggi huruf biasa. Baris noise seperti "Ria hae ees. pee" kalau dibiarkan
    memutus tabel (dikira judul tabel lain) atau menjadi baris angka palsu."""
    if len(words) < 12:
        return words, 0
    hs = sorted(w.h for w in words)
    med = hs[len(hs) // 2]
    keep = []
    for w in words:
        alnum = sum(ch.isalnum() for ch in w.text)
        if (w.conf < 0.65 and alnum <= 4) or (w.h < med * 0.4 and w.conf < 0.9):
            continue
        keep.append(w)
    return keep, len(words) - len(keep)


# ---------------------------------------------------------------------------------------------- baca ulang baris
REREAD_H = 32           # tinggi huruf sasaran saat baca ulang (LSTM Tesseract paling akurat ±30–40 px)
_NUMLIKE = re.compile(r"\d")
_JUNK_LEAD = re.compile(r"^[1lI|:;i!](?=\d)")


def _lines_of(words: list[Word]) -> list[list[Word]]:
    rows: list[list[Word]] = []
    for w in sorted(words, key=lambda w: ((w.y0 + w.y1) / 2, w.x0)):
        cy = (w.y0 + w.y1) / 2
        for r in rows:
            ry = sum((x.y0 + x.y1) / 2 for x in r) / len(r)
            rh = sum(x.y1 - x.y0 for x in r) / len(r)
            if abs(cy - ry) < 0.55 * max(rh, w.y1 - w.y0):
                r.append(w)
                break
        else:
            rows.append([w])
    return [sorted(r, key=lambda w: w.x0) for r in rows]


def _better(orig: Word, new: Word) -> bool:
    """Apakah bacaan ulang `new` jelas lebih lengkap/benar daripada `orig` (aturan konservatif)."""
    a, b = orig.text, new.text
    if a == b or new.conf < 0.6:
        return False
    a_core, b_core = a.strip(".,;:"), b.strip(".,;:")
    if not a_core or not b_core:
        return False
    # titik dua / garis sel terbaca sebagai "1" atau "|" di depan angka: "1289.9" → "289.9"
    if _JUNK_LEAD.match(a_core) and a_core[1:] == b_core.lstrip(":;") and new.conf >= 0.6:
        return True
    # huruf/angka depan atau belakang yang hilang: "82,00" → "482,00", "Ma" → "Majun", "al" → "Asal"
    longer = len(b_core) - len(a_core)
    if 1 <= longer <= 4 and (b_core.endswith(a_core) or b_core.startswith(a_core)) and new.conf >= 0.8:
        if _NUMLIKE.search(a_core) and not re.fullmatch(r"[\d.,]+[A-Za-z%]{0,4}", b_core):
            return False  # angka tidak boleh berubah menjadi teks campuran
        return new.conf >= orig.conf - 0.12
    return False


def _lead_is_colon(img, w: Word) -> bool:
    """Karakter pertama kata ("1289.9") secara visual adalah titik dua: dua bintik terpisah celah, bukan garis tegak."""
    import numpy as np

    n = max(1, len(w.text))
    cw = (w.x1 - w.x0) / n
    x0, x1 = int(w.x0), int(w.x0 + cw * 0.9)
    y0, y1 = int(w.y0), int(w.y1)
    if x1 - x0 < 2 or y1 - y0 < 6:
        return False
    a = np.asarray(img.crop((x0, y0, x1, y1)).convert("L"), dtype=np.uint8)
    dark = a < min(150, int(a.mean() * 0.75))
    rows = dark.any(axis=1)
    if rows.sum() == 0:
        return False
    idx = np.flatnonzero(rows)
    runs = np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)
    runs = [r for r in runs if r.size >= max(1, (y1 - y0) * 0.06)]
    h = y1 - y0
    if len(runs) != 2:
        return False
    gap = runs[1][0] - runs[0][-1]
    # titik dua: dua bintik pendek, celah jelas, keduanya di bawah setengah tinggi huruf
    return gap >= 0.18 * h and all(r.size <= 0.35 * h for r in runs)


def _dedupe_nested(words: list[Word]) -> list[Word]:
    """Buang potongan kata yang kotaknya berada di dalam kata lain yang memuat teksnya ("lan" di dalam "langsung")."""
    keep = []
    for w in words:
        inside = False
        for o in words:
            if o is w or len(o.text) <= len(w.text):
                continue
            ix = max(0.0, min(w.x1, o.x1) - max(w.x0, o.x0))
            iy = max(0.0, min(w.y1, o.y1) - max(w.y0, o.y0))
            area = max(1.0, (w.x1 - w.x0) * (w.y1 - w.y0))
            if ix * iy / area >= 0.7 and w.text.lower().strip(".,:;") in o.text.lower():
                inside = True
                break
        if not inside:
            keep.append(w)
    return keep


def _reread_lines(img, words: list[Word]) -> tuple[list[Word], int]:
    """Baris yang berisi angka atau kata pendek dibaca ulang dari potongan yang diperbesar ke tinggi huruf ideal.
    Semua potongan disusun dalam satu gambar → satu panggilan Tesseract. Hasilnya hanya menggantikan kata asli
    bila jelas lebih lengkap (lihat _better)."""
    from PIL import Image

    lines = [ln for ln in _lines_of(words) if any(_NUMLIKE.search(w.text) or len(w.text) <= 3 for w in ln)]
    if not lines:
        return words, 0
    crops, metas = [], []
    for ln in lines[:120]:
        h = sorted(w.y1 - w.y0 for w in ln)[len(ln) // 2]
        if h < 6:
            continue
        x0 = max(0, int(min(w.x0 for w in ln) - 2.5 * h))
        x1 = min(img.width, int(max(w.x1 for w in ln) + 1.5 * h))
        y0 = max(0, int(min(w.y0 for w in ln) - 0.45 * h))
        y1 = min(img.height, int(max(w.y1 for w in ln) + 0.45 * h))
        f = REREAD_H / h
        crop = img.crop((x0, y0, x1, y1))
        crop = crop.resize((max(1, int(crop.width * f)), max(1, int(crop.height * f))), resample=3)
        crops.append(crop)
        metas.append((ln, x0, y0, f))
    if not crops:
        return words, 0
    gap = REREAD_H
    width = max(c.width for c in crops) + 2 * gap
    height = sum(c.height + gap for c in crops) + gap
    sheet = Image.new("L", (width, height), 255)
    bands = []
    y = gap
    for c, m in zip(crops, metas):
        sheet.paste(c, (gap, y))
        bands.append((y, y + c.height, m))
        y += c.height + gap
    new_words = _run(sheet, 6)
    replaced = 0
    # titik dua yang terbaca "1" di depan angka: dibuktikan dari bentuk karakternya, bukan dari keyakinan OCR
    for i, w in enumerate(words):
        if _JUNK_LEAD.match(w.text) and re.fullmatch(r".\d[\d.,]*\D{0,4}", w.text) and _lead_is_colon(img, w):
            cw = (w.x1 - w.x0) / max(1, len(w.text))
            words[i] = Word(w.text[1:], w.x0 + cw, w.y0, w.x1, w.y1, w.conf)
            replaced += 1
    out = list(words)
    index = {id(w): i for i, w in enumerate(out)}
    for nw in new_words:
        cy = (nw.y0 + nw.y1) / 2
        band = next((b for b in bands if b[0] <= cy <= b[1]), None)
        if not band:
            continue
        ln, x0, y0, f = band[2]
        # koordinat kembali ke gambar asli
        bx0, bx1 = (nw.x0 - gap) / f + x0, (nw.x1 - gap) / f + x0
        by0, by1 = (nw.y0 - band[0]) / f + y0, (nw.y1 - band[0]) / f + y0
        best, best_ov = None, 0.0
        for w in ln:
            ov = min(w.x1, bx1) - max(w.x0, bx0)
            if ov > best_ov:
                best, best_ov = w, ov
        if best is None or best_ov < 0.5 * (best.x1 - best.x0):
            continue
        cand = Word(nw.text, min(best.x0, bx0), min(best.y0, by0), max(best.x1, bx1), max(best.y1, by1), nw.conf)
        if _better(best, cand) and id(best) in index:
            i = index.pop(id(best))
            out[i] = cand
            replaced += 1
    return _dedupe_nested(out), replaced


def ocr_image(img) -> OcrResult | None:
    """OCR berlapis: beberapa mode segmentasi × tingkat pembersihan derau, lalu difusi per posisi kata."""
    from PIL import ImageFilter, ImageOps

    if not available():
        return None
    prepared, notes = _prepare(img)
    # Perataan latar menolong foto (bayangan, sel diarsir) tetapi bisa merugikan scan yang sudah bersih:
    # baca keduanya dengan psm 6 lalu pakai versi yang lebih terbaca.
    reads = []
    for g in (prepared, ImageOps.autocontrast(_flatten(prepared), cutoff=1)):
        c = remove_rules(g)
        reads.append((g, c, _run(c, 6)))
    prepared, clean, _ = max(reads, key=lambda r: _quality(r[2]))
    # kedua bacaan psm 6 digabung per posisi kata (keyakinan tertinggi menang), lalu psm 11 pada versi terbaik
    passes = [r[2] for r in reads] + [_run(clean, 11)]
    fused = _fuse(passes)
    if _mean(fused) < 0.88 or len(fused) < 8:
        strong = clean.filter(ImageFilter.MedianFilter(5))
        passes += [_run(strong, 6), _run(strong, 11)]
        fused = _fuse(passes)
        notes.append("Derau terdeteksi: hasil beberapa pembacaan OCR digabung.")
    fused, dropped = _drop_giants(fused)
    if dropped:
        notes.append(f"Huruf watermark/stempel diabaikan: {dropped}")
    fused, specks = _drop_specks(fused)
    try:
        fused, fixed = _reread_lines(clean, fused)
        if fixed:
            notes.append(f"{fixed} kata/angka dibaca ulang dengan pembesaran karena terbaca terpotong.")
    except Exception:  # baca ulang hanya penyempurnaan; kegagalannya tidak boleh menggagalkan OCR
        log.exception("baca ulang OCR gagal")
    if specks >= 5:
        notes.append(f"{specks} bintik/derau yang terbaca sebagai huruf diabaikan.")
    mean = _mean(fused)
    if fused and mean < 0.7:
        notes.append(f"Kualitas scan rendah (keyakinan OCR rata-rata {mean:.0%}). Periksa angka dengan teliti.")
    return OcrResult(fused, prepared.width, prepared.height, prepared, mean, notes, vertical_rules(prepared))
