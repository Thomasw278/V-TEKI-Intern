"""Mesin ekstraksi berbasis tata letak.

Alur untuk setiap dokumen:
1. `build_layout` mengubah berkas menjadi kata + koordinat (lihat layout.py, ocr.py).
2. `classify_layout` menebak 1 dari 10 kategori (kata kunci berbobot + nama berkas).
3. `extract` mencari setiap field dengan beberapa strategi sekaligus:
   - TABEL   : judul kolom cocok dengan label → nilai di kolom yang sama, baris per baris
               (tabel boleh berlanjut ke halaman berikutnya; baris "Total" dipakai untuk cek silang)
   - ITEM    : baris yang memuat jenis (mis. "Biosolar B40") + angka bersatuan → satu item per baris
   - KANAN   : "Volume ..... 16.000 L"
   - BAWAH   : label di atas, nilai di bawahnya (kolom sejajar), cocok untuk formulir/kotak
   - KIRI    : "16.000 liter solar"
   - ATAS    : angka besar dengan keterangan di bawahnya
   - MATRIKS : label baris × judul kolom (mis. baris "COD" × kolom "Inlet")
   - SATUAN  : angka dengan satuan khas (kWh, m³) tanpa label, skor rendah
   Semua kandidat dinilai (kecocokan satuan, konteks uang/nomor/tanggal, rentang wajar,
   kata "total", keyakinan OCR), lalu nilai yang sama dari beberapa strategi saling menguatkan.
4. Hasil: daftar item (baris) berisi field + keyakinan + kotak sumber + alternatif.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from .catalog import DOC_TYPE_BY_CODE, DOC_TYPES, country_in_text, country_iso
from .layout import DocLayout, Line, Page, Segment, Word, layout_from_text
from .rules import (
    ADDITIVE, ID_CONTEXT_RE, MONEY_BEFORE_RE, MONEY_HEADER_RE, MONTH_NAME_RE, MONTHS, N_STANDARD, NPK_GRADE_RE, RATE_AFTER_RE,
    RULES, SKIP_ROW_RE, TARGET, TOTAL_RE, TOTAL_WORD_RE, UNIT_ONLY_RE, UNIT_RE, Rule, TypeRules, product_rule, unit_info,
)

# ====================================================================== angka
_ID_SIGNS = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3}){2,}(?![\d.]|,\d{3})|\d,\d{1,2}(?![\d.,])|\d{1,3}(?:\.\d{3})+,\d|(?<![\d.,])0,\d")
_EN_SIGNS = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3}){2,}(?![\d,]|\.\d{3})|\d\.\d{1,2}(?![\d.,])|\d{1,3}(?:,\d{3})+\.\d|(?<![\d.,])0\.\d")


def number_style(text: str) -> str | None:
    """Gaya angka dokumen dari angka yang tidak ambigu: "id" (1.234,5) atau "en" (1,234.5).

    Dipakai untuk memutus angka ambigu seperti "10,339" (Indonesia: 10,339; Inggris: 10339).
    Tanggal (12.03.2026) dan jam disingkirkan dulu supaya tidak dihitung sebagai tanda desimal.
    """
    t = re.sub(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b|\b\d{1,2}[.:]\d{2}(?::\d{2})?\s*(?:wib|wita|wit)\b", " ", text or "", flags=re.I)
    # nomor identitas, bukan besaran: NPWP (01.234.567.8-215.000), standar (SNI 6989.59:2008, ISO 17025:2017),
    # nomor surat/kode (SJ-2601/0001, B105d) — angka yang menempel pada huruf, "-", "/" atau ":" tidak dipakai
    t = re.sub(r"\S*\d[\d.,]*[-/:_][\w.,:/-]*|\S*[-/:_][\d.,]*\d[\w.,]*|\S*[A-Za-z]\d[\d.,]*\S*|\S*\d[\d.,]*[A-Za-z]{1,3}\d\S*",
               " ", t)
    t = re.sub(r"\b(?:npwp|nik|nib|no\.?|nomor|sni|iso|iec|ver(?:si)?\.?|v)\s*[:.]?\s*[\d.,]+", " ", t, flags=re.I)
    n_id, n_en = len(_ID_SIGNS.findall(t)), len(_EN_SIGNS.findall(t))
    if n_id > n_en * 1.5:
        return "id"
    if n_en > n_id * 1.5:
        return "en"
    # tidak ada angka penentu: ikuti bahasa dokumen (EYD: koma = desimal, titik = ribuan)
    low = t.lower()
    w_id = len(_ID_WORDS.findall(low))
    w_en = len(_EN_WORDS.findall(low))
    if w_id >= 3 and w_id > w_en * 1.5:
        return "id"
    if w_en >= 3 and w_en > w_id * 1.5:
        return "en"
    return None


_ID_WORDS = re.compile(r"\b(?:dan|yang|dengan|untuk|dari|jumlah|bulan|tanggal|nomor|tahun|limbah|pemakaian|keterangan|"
                       r"bahan|bakar|pupuk|luas|jenis|sumber|pengelolaan|pengolahan|rekap|laporan|catatan|berat|"
                       r"neraca|triwulan|pabrik|kebun|blok|harga|bayar|kepada|surat|oleh)\b")
_EN_WORDS = re.compile(r"\b(?:the|and|of|for|with|from|amount|month|date|number|year|waste|usage|consumption|total|"
                       r"invoice|period|billing|customer|quantity|weight|report|due|paid|to)\b")


def _style_text(layout: DocLayout) -> str:
    """Teks untuk menebak gaya angka. Sel angka asli spreadsheet ("4.2", "16000") sudah kanonik — ditulis
    oleh pembaca, bukan oleh pembuat dokumen — jadi tidak dipakai sebagai bukti gaya."""
    out = []
    for p in layout.pages:
        for ln in p.lines:
            segs = [sg.text for sg in ln.segments]
            if p.kind == "sheet":
                segs = [t for t in segs if not re.fullmatch(r"-?\d+(?:\.\d+)?%?", t.strip())]
            out.append("   ".join(segs))
    return "\n".join(out)


def parse_number(raw: str, style: str | None = None) -> Decimal | None:
    """Angka gaya Indonesia/Inggris → Decimal.

    1.533.400 → 1533400 · 16.000,50 → 16000.50 · 1,533,400.5 → 1533400.5 · 0,72 → 0.72
    Ambigu (satu pemisah + tepat 3 digit): "10,339" / "2.198" mengikuti `style` dokumen; tanpa gaya
    yang jelas dianggap pemisah ribuan.
    """
    s = (raw or "").strip().replace(" ", "").replace(" ", "")
    s = re.sub(r",-$", "", s)
    s = re.sub(r"[^\d.,-]", "", s)
    if not re.search(r"\d", s):
        return None
    has_dot, has_comma = "." in s, "," in s
    try:
        if has_dot and has_comma:
            if s.rfind(",") > s.rfind("."):
                s = s.replace(".", "").replace(",", ".")
            else:
                s = s.replace(",", "")
        elif has_comma:
            parts = s.split(",")
            if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 3
                                  and parts[0] not in ("0", "") and style != "id"):
                s = s.replace(",", "")
            else:
                s = s.replace(",", ".")
        elif has_dot:
            parts = s.split(".")
            if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and parts[0] not in ("0", "") and style != "en"):
                s = s.replace(".", "")
        return Decimal(s)
    except InvalidOperation:
        return None


_OCR_MAP = str.maketrans({"O": "0", "o": "0", "D": "0", "I": "1", "l": "1", "|": "1", "S": "5", "B": "8"})


def fix_ocr_token(tok: str) -> str:
    """Perbaiki salah baca OCR di dalam angka (O→0, l→1, S→5) tanpa menyentuh kata biasa."""
    core = tok.rstrip(".,:;")
    if re.fullmatch(r"[BbSs]\d{2}", core):
        return tok  # B40, S35: kode campuran biodiesel, bukan angka
    m = re.fullmatch(r"([A-Z]{1,2}?)([\dO]{1,4}[A-Z]?)", core)
    if m and any(c.isdigit() for c in m.group(2)):
        # kode blok/afdeling (D03, B07, AB12): huruf depan tetap huruf, hanya O di bagian angka → 0
        return m.group(1) + m.group(2).replace("O", "0") + tok[len(core):]
    if len(core) >= 2 and re.fullmatch(r"[\dOoDIl|SB.,]+", core):
        digits = sum(c.isdigit() for c in core)
        if digits >= 2 and digits >= len(core) * 0.5:
            return core.translate(_OCR_MAP) + tok[len(core):]
    return tok


def plain(v: Decimal) -> str:
    s = format(v.normalize(), "f")
    return s


def _fmt_id(v: Decimal) -> str:
    """Format angka gaya Indonesia untuk catatan: 345200 → 345.200; 0,5 → 0,5."""
    q = v.normalize()
    whole, _, frac = format(q, "f").partition(".")
    neg = whole.startswith("-")
    whole = whole.lstrip("-")
    grouped = f"{int(whole):,}".replace(",", ".") if whole else "0"
    return ("-" if neg else "") + grouped + (f",{frac}" if frac else "")


# ====================================================================== pandangan baris
NUM_RE = re.compile(r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?")
DATE_RE = re.compile(
    r"\b\d{1,2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*(?:19|20)?\d{2}\b|\b(?:19|20)\d{2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,2}\b"
    r"|\b\d{1,2}\s+(?:" + MONTH_NAME_RE + r")\.?\s+(?:19|20)\d{2}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b|\b\d{11,}\b", re.I)
MONTH_YEAR_RE = re.compile(r"\b(?:" + MONTH_NAME_RE + r")\.?(?:\s*((?:19|20)\d{2})|\s?['`-]\s?(\d{2}))\b(?![.,]\d)", re.I)


@dataclass
class Num:
    start: int
    end: int
    raw: str
    value: Decimal
    unit_text: str
    unit_dim: str | None
    unit_factor: Decimal
    unit_end: int
    money: bool
    rate: bool
    seg: int
    words: list[Word]
    year_ctx: bool = False


@dataclass
class View:
    page: Page
    line: Line
    text: str
    low: str
    spans: list[tuple[int, int, Word, int]]       # (start, end, word, segment)
    seg_spans: list[tuple[int, int]]
    nums: list[Num] = field(default_factory=list)
    style: str | None = None

    @property
    def kind(self) -> str:
        return self.page.kind

    def words_in(self, a: int, b: int) -> list[Word]:
        return [w for s, e, w, _ in self.spans if e > a and s < b]

    def seg_at(self, pos: int) -> int:
        for i, (s, e) in enumerate(self.seg_spans):
            if s <= pos < e + 1:
                return i
        return len(self.seg_spans) - 1

    def seg_text(self, i: int) -> str:
        s, e = self.seg_spans[i]
        return self.text[s:e]

    def seg_range(self, i: int) -> tuple[float, float]:
        seg = self.line.segments[i]
        return seg.x0, seg.x1


def _build_view(page: Page, line: Line, style: str | None = None) -> View:
    parts: list[str] = []
    spans = []
    seg_spans = []
    pos = 0
    for si, seg in enumerate(line.segments):
        if si:
            parts.append("   ")
            pos += 3
        s0 = pos
        for wi, w in enumerate(seg.words):
            if wi:
                parts.append(" ")
                pos += 1
            t = fix_ocr_token(w.text) if page.ocr else w.text
            spans.append((pos, pos + len(t), w, si))
            parts.append(t)
            pos += len(t)
        seg_spans.append((s0, pos))
    text = "".join(parts)
    v = View(page, line, text, text.lower(), spans, seg_spans, style=style)
    v.nums = _find_numbers(v)
    return v


def _find_numbers(v: View) -> list[Num]:
    masked = list(v.text)
    for rx in (DATE_RE, MONTH_YEAR_RE):
        for m in rx.finditer(v.text):
            if rx is MONTH_YEAR_RE:
                g = 1 if m.group(1) else 2
                a, b = m.start(g), m.end(g)
            else:
                a, b = m.start(), m.end()
            for i in range(a, b):
                masked[i] = " "
    masked_s = "".join(masked)
    out = []
    for m in NUM_RE.finditer(masked_s):
        a, b = m.start(), m.end()
        prev = v.text[a - 1] if a else " "
        prev2 = v.text[a - 2] if a > 1 else " "
        if prev.isalnum() or prev in "/@#_-" or (prev in ".:" and prev2.isalnum()):
            continue
        nxt = v.text[b:b + 2]
        if re.match(r"[-/]\d", nxt) or (nxt[:1].isalpha() and not UNIT_RE.match(v.text[b:b + 12])):
            # kode / rentang / tanggal (mis. 15-15-6-4, 12AB)
            continue
        if re.match(r":\d{4}\b", v.text[b:b + 5]) or re.search(
                r"\b(?:sni|iso|iec|astm|apha|usepa|epa|npwp|nib|nik|sk|no|nomor|rt|rw)\.?\s*(?:[a-z]{2,6}\s*)?$", v.low[max(0, a - 12):a]):
            # nomor standar/identitas: "SNI 6989.59:2008", "ISO 17025:2017", "NPWP 01.234…", "No. 7"
            continue
        value = parse_number(m.group(0), v.style)
        if value is None:
            continue
        rest = v.text[b:b + 24]
        um = UNIT_RE.match(rest)
        unit_text, dim, factor, uend = "", None, Decimal(1), b
        if um:
            unit_text = um.group("u")
            info = unit_info(unit_text)
            if info:
                dim, factor = info
                uend = b + um.end()
        money = bool(MONEY_BEFORE_RE.search(v.text[max(0, a - 6):a])) or v.text[b:b + 2] == ",-"
        rate = bool(RATE_AFTER_RE.match(v.text[uend:uend + 10]))
        seg = v.seg_at(a)
        # angka berbentuk tahun (2026) setelah "tahun/periode/Januari" adalah tahun, bukan kuantitas;
        # angka lain ("Januari   21.704" di tabel bulanan) tetap kuantitas
        year_like = value == value.to_integral() and 1900 <= value <= 2100 and not re.search(r"[.,]", m.group(0))
        year_ctx = year_like and bool(re.search(r"(tahun|th\.?|thn|periode|year|selama|sejak|hingga|sampai|s/d|semester|"
                                                r"triwulan|tw|q[1-4]|fy|anggaran|budget|" + MONTH_NAME_RE + r")\W{0,3}$",
                                                v.low[max(0, a - 14):a]))
        out.append(Num(a, b, m.group(0), value, unit_text, dim, factor, uend, money, rate, seg, v.words_in(a, uend), year_ctx))
    return out



MONTH_PATTERNS = [
    (re.compile(r"\b(" + MONTH_NAME_RE + r")\.?[\s,/'`-]*((?:19|20)\d{2})\b", re.I), "name"),
    (re.compile(r"(?<![\d/.-])(0?[1-9]|1[0-2])\s*[/.-]\s*((?:19|20)\d{2})(?![\d/.-])"), "mm/yyyy"),
    (re.compile(r"(?<![\d/.-])((?:19|20)\d{2})\s*[/.-]\s*(0?[1-9]|1[0-2])(?:\s*[/.-]\s*\d{1,2})?(?![\d])"), "yyyy-mm"),
    (re.compile(r"(?<![\d/.-])\d{1,2}\s*[/.-]\s*(0?[1-9]|1[0-2])\s*[/.-]\s*((?:19|20)\d{2})(?![\d])"), "date"),
]


def months_spans(text: str) -> list[tuple[int, int, int, int, str]]:
    """Semua penyebutan bulan-tahun: (tahun, bulan, awal, akhir, jenis)."""
    out = []
    taken: list[tuple[int, int]] = []
    for rx, kind in MONTH_PATTERNS:
        for m in rx.finditer(text):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            if kind == "name":
                mon, yr = MONTHS[m.group(1).lower()], int(m.group(2))
                if re.search(r"(?<![\d.,])\d{1,2}\s*$", text[max(0, m.start() - 4):m.start()]):
                    kind = "day"  # "3 Februari 2026" adalah tanggal, bukan periode
            elif kind == "mm/yyyy":
                mon, yr = int(m.group(1)), int(m.group(2))
            elif kind == "yyyy-mm":
                yr, mon = int(m.group(1)), int(m.group(2))
            else:
                mon, yr = int(m.group(1)), int(m.group(2))
            taken.append((m.start(), m.end()))
            out.append((yr, mon, m.start(), m.end(), kind))
    return out


def months_in(text: str) -> list[tuple[int, int]]:
    return [(y, m) for y, m, _, _, _ in months_spans(text)]

# ====================================================================== kandidat
@dataclass
class Cand:
    key: str
    value: str
    score: float
    method: str
    page: int
    words: list[Word]
    snippet: str
    unit: str = ""
    num: Decimal | None = None


@dataclass
class FieldResult:
    key: str
    value: str
    unit: str
    confidence: float
    snippet: str
    page: int | None
    bbox: dict | None
    method: str
    alternatives: list[dict] = field(default_factory=list)


@dataclass
class ExtractionResult:
    items: list[dict[str, FieldResult]]
    notes: list[str]
    meta: dict
    mode: str  # tabel | item | kunci-nilai | kosong


@lru_cache(maxsize=512)
def _rx(parts: tuple[str, ...]) -> re.Pattern | None:
    if not parts:
        return None
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])", re.I)


def _norm_key(v: Decimal | str) -> str:
    if isinstance(v, Decimal):
        return plain(v.quantize(Decimal("0.000001")))
    return re.sub(r"\s+", " ", str(v)).strip().lower()


def _combine(cands: list[Cand], layout: DocLayout) -> FieldResult | None:
    if not cands:
        return None
    groups: dict[str, list[Cand]] = {}
    for c in cands:
        groups.setdefault(_norm_key(c.num if c.num is not None else c.value), []).append(c)
    ranked = []
    for k, cs in groups.items():
        cs.sort(key=lambda c: c.score, reverse=True)
        p_not = 1.0
        for c in cs[:4]:
            p_not *= 1 - min(c.score, 0.98) * 0.92
        combined = min(0.99, max(cs[0].score, 1 - p_not))
        ranked.append((combined, cs[0], cs))
    ranked.sort(key=lambda t: t[0], reverse=True)
    best_score, best, members = ranked[0]
    conf = best_score
    if len(ranked) > 1 and ranked[1][0] >= best_score * 0.85:
        conf *= 0.8
    methods = sorted({c.method for c in members}, key=lambda m: -max(c.score for c in members if c.method == m))
    alts = []
    for sc, c, _ in ranked[1:4]:
        alts.append({"value": c.value, "unit": c.unit, "confidence": round(min(sc, 0.99), 2), "snippet": c.snippet[:160],
                     "page": c.page, "bbox": layout.bbox(c.page, c.words), "method": c.method})
    return FieldResult(best.key, best.value, best.unit, round(min(conf, 0.99), 2), best.snippet[:220], best.page,
                       layout.bbox(best.page, best.words), "+".join(methods[:3]), alts)


# Field yang nilainya di luar rentang dibuang, bukan sekadar diturunkan keyakinannya: SEE > 60 t CO2e/t tidak ada
# di barang mana pun, dan angka seperti itu langsung melipatgandakan emisi tertanam CBAM.
HARD_RANGE = frozenset({"see_supplier", "see_supplier_dir", "see_supplier_indir"})


def _convert(rule: Rule, n: Num, inherited: tuple[str, Decimal, str] | None) -> tuple[Decimal, float, str] | None:
    """Nilai dalam satuan target field + faktor skor dari kecocokan satuan."""
    if n.money or n.rate:
        return None
    want = TARGET.get(rule.unit)
    want_dim = want[0] if want else None
    if n.unit_dim:
        if want_dim and n.unit_dim != want_dim:
            return None
        if want_dim is None and n.unit_dim == "pct" and rule.key != "ch4_fraction":
            return None
        f = 0.8 if re.match(r"sak|karung|zak|bag", n.unit_text, re.I) else 1.0
        base = n.value * n.unit_factor
        unit_label = n.unit_text
    elif inherited and (want_dim is None or inherited[0] == want_dim):
        f = 0.95
        base = n.value * inherited[1]
        unit_label = inherited[2]
    else:
        f = 0.9 if want_dim is None else (0.5 if rule.unit_required else 0.78)
        base = n.value * (want[1] if want else 1)
        unit_label = ""
    val = base / want[1] if want else n.value
    if rule.key == "ch4_fraction" and val > 1:
        val = val / 100
    if rule.rng and not (rule.rng[0] <= float(val) <= rule.rng[1]):
        if rule.key in HARD_RANGE:
            return None  # mustahil secara fisik (mis. SEE 7.308 t CO2e/t = kode HS yang salah baca)
        f *= 0.25
    if not n.unit_dim and n.value == n.value.to_integral() and 1990 <= n.value <= 2100 and "." not in n.raw and "," not in n.raw:
        if n.year_ctx:
            return None  # "tahun 2025", "periode 2025", "s/d 2025"
        if not inherited:
            f *= 0.35  # kemungkinan tahun
    return val, f, unit_label


def _ocr_factor(words: list[Word]) -> float:
    if not words:
        return 1.0
    return 0.6 + 0.4 * min(w.conf for w in words)


def _inherited_unit(text: str) -> tuple[str, Decimal, str] | None:
    """Satuan di label/judul kolom: 'Volume (L)', 'Pemakaian kWh', 'Berat [ton]'."""
    for m in re.finditer(r"[(\[]\s*([^)\]]{1,14})\s*[)\]]", text):
        info = unit_info(m.group(1))
        if info:
            return info[0], info[1], m.group(1).strip()
    for tok in re.findall(r"[a-zA-Z³%/\-]+\d?", text):
        if tok.lower() in ("t", "l", "lt", "ha", "mt"):
            continue  # terlalu pendek untuk disimpulkan dari teks label
        info = unit_info(tok)
        if info:
            return info[0], info[1], tok
    return None


def _reject_ctx(rule: Rule, text: str) -> bool:
    rx = _rx(tuple(rule.reject))
    return bool(rx and rx.search(text))


def _avoid_factor(rule: Rule, v: View) -> float:
    rx = _rx(tuple(rule.avoid))
    return 0.45 if rx and rx.search(v.low) else 1.0


def _overlaps(a: tuple[float, float], b: tuple[float, float], kind: str) -> bool:
    if kind == "sheet":
        return int(a[0]) <= int(b[0]) < max(int(a[1]), int(a[0]) + 1) or int(b[0]) <= int(a[0]) < max(int(b[1]), int(b[0]) + 1)
    w = max(a[1] - a[0], 1.0)
    tol = w * 0.35 + (2 if kind == "text" else 6)
    return b[1] >= a[0] - tol and b[0] <= a[1] + tol


# Field penanda baris: nilainya khas per baris, jadi tidak boleh disalin dari bagian lain dokumen ke banyak baris.
ROW_IDENTITY = {"block", "billing_month", "planting_year"}


class Extractor:
    def __init__(self, layout: DocLayout, tr: TypeRules, extra_rules: list[Rule] | None = None):
        self.layout = layout
        self.tr = tr
        self.rules: list[Rule] = list(tr.rules) + list(extra_rules or [])
        self.style = number_style(_style_text(layout))
        self.pages: list[list[View]] = [[_build_view(p, ln, self.style) for ln in p.lines] for p in layout.pages]
        self.notes: list[str] = []
        anchors_all = tuple(a for r in self.rules for a in r.anchors)
        self._any_anchor = _rx(anchors_all)
        # label lain di dalam nilai teks (OCR menyatukan dua pasangan label–nilai: "Rangka baja Pos tarif (HS)")
        self._label_rx = _rx(tuple(a for a in anchors_all if r"\s" in a))

    # ------------------------------------------------------------------ angka (kunci–nilai)
    def kv_number(self, rule: Rule) -> list[Cand]:
        cands: list[Cand] = []
        strong, weak = _rx(rule.anchors), _rx(rule.weak)
        other = _rx(tuple(a for r in self.rules if r.key != rule.key and r.kind == "number" for a in r.anchors))

        def add(v: View, n: Num, score: float, method: str, extra_words: list[Word], snippet: str | None = None,
                inherited=None, ctx_text: str = ""):
            if not n.unit_dim and not inherited:
                inherited = self._column_unit(views, li, n)  # "Berat (Kg)" di judul kolom di atas angka
            if not n.unit_dim and not inherited and (_reject_ctx(rule, ctx_text or v.seg_text(n.seg)) or ID_CONTEXT_RE.search(ctx_text or v.seg_text(n.seg))):
                return False
            conv = _convert(rule, n, inherited)
            if conv is None:
                return False
            val, f, unit_label = conv
            s = score * f * _ocr_factor(n.words) * _avoid_factor(rule, v)
            if TOTAL_WORD_RE.search(v.low):
                s *= 1.12
            cands.append(Cand(rule.key, plain(val), min(s, 0.99), method, v.page.number, extra_words + n.words,
                              snippet or v.text, rule.unit or unit_label, val))
            return True

        def usable(n: Num) -> bool:
            return not n.money and not n.rate and not n.year_ctx

        for views in self.pages:
            for li, v in enumerate(views):
                for strength, rx in ((1.0, strong), (0.8, weak)):
                    if rx is None:
                        continue
                    for am in rx.finditer(v.low):
                        if re.search(r"(?:\bper|/|@)\s*$", v.low[max(0, am.start() - 5):am.start()]):
                            continue  # "per liter", "/kWh" = satuan harga, bukan label
                        a_seg = v.seg_at(am.start())
                        a_words = v.words_in(am.start(), am.end())
                        inherited = _inherited_unit(v.seg_text(a_seg))
                        # KANAN
                        right = [n for n in v.nums if n.start >= am.end() and usable(n)]
                        for k, n in enumerate(right[:3]):
                            between = v.low[am.end():n.start]
                            pen = 0.4 if other and other.search(between) else 1.0
                            gap_words = len([t for t in re.split(r"[\s:=.\-–>]+", between) if t and not UNIT_ONLY_RE.match(t)])
                            prox = max(0.55, 1.0 - 0.07 * gap_words - 0.12 * k)
                            add(v, n, strength * prox * pen, "kanan", a_words, inherited=inherited,
                                ctx_text=v.text[am.start():n.unit_end])
                        # KIRI
                        left = [n for n in v.nums if n.end <= am.start() and usable(n)]
                        if left:
                            n = left[-1]
                            between = v.low[n.unit_end:am.start()]
                            if len(between.split()) <= 3:
                                pen = 0.4 if other and other.search(between) else 1.0
                                add(v, n, strength * 0.62 * pen, "kiri", a_words, inherited=inherited,
                                    ctx_text=v.text[n.start:am.end()])
                        # BAWAH / ATAS (kolom sejajar)
                        if not any(n.seg == a_seg for n in right):
                            arange = v.seg_range(a_seg)
                            for direction, base, maxd in ((1, 0.9, 4), (-1, 0.55, 2)):
                                for d in range(1, maxd + 1):
                                    j = li + direction * d
                                    if j < 0 or j >= len(views):
                                        break
                                    w = views[j]
                                    if rx.search(w.low):
                                        break
                                    hit = None
                                    for n in w.nums:
                                        if usable(n) and _overlaps(arange, w.seg_range(n.seg), v.kind):
                                            hit = n
                                            break
                                    if hit:
                                        emph = 1.25 if a_words and hit.words and hit.words[0].h > 1.4 * a_words[0].h else 1.0
                                        ok = add(w, hit, strength * (base - 0.1 * (d - 1)) * emph, "bawah" if direction > 0 else "atas",
                                                 a_words if v.page is w.page and abs(d) <= 2 else [],
                                                 snippet=f"{v.text}  ↓  {w.text}" if direction > 0 else f"{w.text}  ↑  {v.text}",
                                                 inherited=inherited)
                                        if ok:
                                            break
                # SATUAN (tanpa label)
                want = TARGET.get(rule.unit)
                if want and (rule.primary or rule.free_unit):
                    for n in v.nums:
                        if n.unit_dim == want[0] and not n.money and not n.rate:
                            if other and other.search(v.low) and not (strong and strong.search(v.low)):
                                continue
                            add(v, n, 0.42, "satuan", [])
        # MATRIKS
        if rule.row_label and rule.col_label:
            cands.extend(self._matrix(rule))
        return cands

    @staticmethod
    def _column_unit(views: list[View], li: int, n: Num) -> tuple[str, Decimal, str] | None:
        """Satuan dari judul kolom di atas angka (maks. 6 baris), mis. "Berat (Kg)" di atas "44.440"."""
        if not n.words:
            return None
        x0, x1 = n.words[0].x0, n.words[-1].x1
        for k in range(1, 7):
            if li - k < 0:
                break
            w = views[li - k]
            best = None
            for i, sg in enumerate(w.line.segments):
                if not sg.words:
                    continue
                a, b = min(t.x0 for t in sg.words), max(t.x1 for t in sg.words)
                if w.kind == "sheet":
                    gap = 0.0 if int(a) == int(x0) else 99.0
                else:
                    gap = max(0.0, a - x1, x0 - b)  # 0 = bertumpang-tindih; angka rata kanan sedikit di luar judul
                    if gap > max(b - a, x1 - x0) * 0.8:
                        continue
                if best is None or gap < best[0]:
                    best = (gap, i)
            if best:
                seg = w.seg_text(best[1])
                if re.search(r"[A-Za-z]{3,}", seg) and not re.search(r"\d", re.sub(r"\([^)]*\)", "", seg)):
                    u = _inherited_unit(seg)
                    if u:
                        return u
        return None

    def _matrix(self, rule: Rule) -> list[Cand]:
        row_rx, col_rx = re.compile(rule.row_label, re.I), re.compile(rule.col_label, re.I)
        out = []
        for views in self.pages:
            for li, v in enumerate(views):
                if not v.line.segments or not row_rx.search(v.seg_text(0).lower()) or not v.nums:
                    continue
                for j in range(li - 1, max(-1, li - 8), -1):
                    h = views[j]
                    if not any(col_rx.search(h.seg_text(i).lower()) for i in range(len(h.line.segments))):
                        continue
                    # judul kolom bisa terbungkus beberapa baris ("Outlet IPAL (ke Land" / "Application)") dan
                    # bersisipan dengan judul kolom lain ("Inlet Kolam Anaerob" di baris tengah). Semua potongan
                    # judul dari baris j sampai baris data digabung per kolom menurut tumpang-tindih horizontal.
                    cols = self._header_columns([w for w in views[j:li] if not w.nums or w is h], h.kind)
                    for n in v.nums:
                        if not n.words:
                            continue
                        x0, x1 = n.words[0].x0, n.words[-1].x1
                        cx = (x0 + x1) / 2
                        best = min(cols, key=lambda c: (0 if c[0] - 1 <= cx <= c[1] + 1 else 1,
                                                        -max(0.0, min(c[1], x1) - max(c[0], x0)),
                                                        abs((c[0] + c[1]) / 2 - cx)))
                        if col_rx.search(best[2].lower()) and not (rule.key.endswith("_in_mgl") and
                                                                   re.search(r"outlet|keluar|effluent", best[2], re.I)):
                            row_unit = next((unit_info(v.seg_text(i)) for i in range(len(v.line.segments))
                                             if UNIT_ONLY_RE.match(v.seg_text(i).strip())), None)
                            inh = (row_unit[0], row_unit[1], "") if row_unit else _inherited_unit(v.seg_text(0))
                            conv = _convert(rule, n, inh)
                            if conv:
                                val, f, ul = conv
                                out.append(Cand(rule.key, plain(val), 0.9 * f * _ocr_factor(n.words), "matriks",
                                                v.page.number, n.words, f"{best[2]}  ↓  {v.text}", rule.unit, val))
                    break
        return out

    def _header_columns(self, lines: list[View], kind: str) -> list[tuple[float, float, str]]:
        """Potongan judul dari beberapa baris → kolom (x0, x1, teks gabungan), digabung bila bertumpang-tindih.
        Rentang tiap potongan memakai garis sel tabel bila ada (lihat _column_bands)."""
        cols: list[list] = []
        for w in lines:
            bands = self._column_bands(w)
            for i, _sg in enumerate(w.line.segments):
                a, b = bands[i]
                t = w.seg_text(i)
                hit = next((c for c in cols if min(c[1], b) - max(c[0], a) > 0 and kind != "sheet"), None)
                if hit:
                    hit[2] = hit[2] + " " + t  # rentang kolom tetap dari baris judul pertama
                else:
                    cols.append([a, b, t])
        return [tuple(c) for c in cols]

    # ------------------------------------------------------------------ teks / enum / bulan
    def kv_text(self, rule: Rule) -> list[Cand]:
        cands: list[Cand] = []
        anchor = _rx(rule.anchors)
        val_rx = re.compile(rule.values, re.I) if rule.values else None
        primary = self.tr.primary
        prim_rx = _rx(primary.anchors) if primary else None
        for views in self.pages:
            for li, v in enumerate(views):
                am = anchor.search(v.low) if anchor else None
                if val_rx:
                    for m in val_rx.finditer(v.text):
                        if rule.kind != "enum" and not am:
                            continue
                        if am and m.start() < am.start() and rule.kind != "enum":
                            continue
                        val = re.sub(r"\s+", " ", m.group(0)).strip(" .,:;-")
                        if not val:
                            continue
                        s = 0.93 if am else 0.66
                        if prim_rx and prim_rx.search(v.low):
                            s += 0.04
                        if any(n.unit_dim for n in v.nums):
                            s += 0.03
                        cands.append(Cand(rule.key, val, min(s, 0.97) * _ocr_factor(v.words_in(m.start(), m.end())),
                                          "label" if am else "pola", v.page.number, v.words_in(m.start(), m.end()), v.text))
                    if am and rule.kind == "text" and not val_rx.search(v.text[am.end():]):
                        # nilai di bawah label
                        if li + 1 < len(views):
                            w = views[li + 1]
                            for m in val_rx.finditer(w.text):
                                if _overlaps(v.seg_range(v.seg_at(am.start())), w.seg_range(w.seg_at(m.start())), v.kind):
                                    cands.append(Cand(rule.key, m.group(0).strip(), 0.8, "bawah", w.page.number,
                                                      w.words_in(m.start(), m.end()), f"{v.text}  ↓  {w.text}"))
                elif am:
                    val, words, method, snip = self._text_after(views, li, v, am)
                    if rule.key == "country" and not (val and country_iso(val)):
                        # OCR kadang menempelkan nilai ke label ("Country of origlindia"): cari nama negara di baris itu
                        found = country_in_text(v.text[am.start():])
                        if found:
                            val, method, words, snip = found, "kanan", v.words_in(am.start(), len(v.text)), v.text
                    if val:
                        cands.append(Cand(rule.key, val, 0.86 if method == "kanan" else 0.74, method, v.page.number, words, snip))
        if rule.key == "supplier" and not cands:
            # nama perusahaan di kop surat (bagian atas halaman pertama)
            for v in self.pages[0][:8] if self.pages else []:
                m = re.search(rule.values or "", v.text)
                if m:
                    cands.append(Cand(rule.key, m.group(0).strip(), 0.7, "kop", v.page.number, v.words_in(m.start(), m.end()), v.text))
                    break
        return cands

    def _cut_label(self, text: str) -> str:
        """Potong nilai di depan label dua kata atau lebih milik field lain ("… Pos tarif (HS)", "… CN code")."""
        if not self._label_rx:
            return text
        for m in self._label_rx.finditer(text.lower()):
            if m.start() > 0 and " " in m.group(0).strip():
                return text[:m.start()].strip(" :=-–.,;(")
        return text

    def _text_after(self, views, li, v: View, am) -> tuple[str, list[Word], str, str]:
        seg = v.seg_at(am.start())
        s_end = v.seg_spans[seg][1]
        tail = self._cut_label(v.text[am.end():s_end].strip(" :=-–.\t"))
        if len(tail) >= 2:
            return tail[:80], v.words_in(am.end(), s_end), "kanan", v.text
        if seg + 1 < len(v.seg_spans):
            t = self._cut_label(v.seg_text(seg + 1).strip(" :=-–."))
            if t:
                a, b = v.seg_spans[seg + 1]
                return t[:80], v.words_in(a, b), "kanan", v.text
        if li + 1 < len(views):
            w = views[li + 1]
            for i in range(len(w.line.segments)):
                if _overlaps(v.seg_range(seg), w.seg_range(i), v.kind):
                    t = w.seg_text(i).strip(" :=-–.")
                    if t and not (self._any_anchor and self._any_anchor.fullmatch(t.lower())):
                        a, b = w.seg_spans[i]
                        return t[:80], w.words_in(a, b), "bawah", f"{v.text}  ↓  {w.text}"
        return "", [], "", ""

    def kv_month(self, rule: Rule) -> list[Cand]:
        """Bulan tagihan: bulan yang paling dekat di kanan/bawah label, bukan sembarang tanggal di baris yang sama.

        "Periode Tagihan : Januari 2026   Tanggal Cetak : 3 Februari 2026" → Januari (Februari milik label lain).
        """
        cands = []
        anchor = _rx(rule.anchors)
        avoid = _rx(tuple(rule.avoid))
        label_word = re.compile(r"[a-z]{3,}")
        for views in self.pages:
            for v in views:
                anchors = list(anchor.finditer(v.low)) if anchor else []
                for yr, mon, a, b, kind in months_spans(v.text):
                    near = [m for m in anchors if m.end() <= a]
                    am = near[-1] if near else None
                    local = v.low[max(0, a - 28):a]
                    if am is not None:
                        between = v.low[am.end():a]
                        words = [w for w in label_word.findall(between) if w not in MONTHS]
                        owned = not words  # tidak ada label lain di antara label dan bulan
                        local = between
                    else:
                        owned = False
                    if owned:
                        s = {"name": 0.95, "mm/yyyy": 0.93, "yyyy-mm": 0.9, "day": 0.62, "date": 0.6}.get(kind, 0.6)
                        method = "label"
                    else:
                        s = {"name": 0.5, "mm/yyyy": 0.48, "yyyy-mm": 0.45, "day": 0.22, "date": 0.2}.get(kind, 0.3)
                        method = "pola"
                    if avoid and avoid.search(local):
                        s *= 0.3
                    cands.append(Cand(rule.key, f"{yr:04d}-{mon:02d}", s, method, v.page.number, v.words_in(a, b), v.text))
            # label di atas, bulan di bawahnya (kotak formulir)
            for li, v in enumerate(views):
                am = anchor.search(v.low) if anchor else None
                if not am or months_spans(v.text[am.end():]):
                    continue
                if avoid and avoid.search(v.low[max(0, am.start() - 12):am.end()]):
                    continue
                arange = v.seg_range(v.seg_at(am.start()))
                for w in views[li + 1:li + 3]:
                    for yr, mon, a, b, kind in months_spans(w.text):
                        if _overlaps(arange, w.seg_range(w.seg_at(a)), v.kind) and kind not in ("date", "day"):
                            cands.append(Cand(rule.key, f"{yr:04d}-{mon:02d}", 0.9, "bawah",
                                              w.page.number, w.words_in(a, b), f"{v.text}  ↓  {w.text}"))
        return cands

    def field(self, rule: Rule) -> FieldResult | None:
        if rule.kind == "number":
            cands = self.kv_number(rule)
            if rule.key == "kwh_purchased":
                cands.extend(self._lwbp_wbp(rule))
        elif rule.kind == "month":
            cands = self.kv_month(rule)
        else:
            cands = self.kv_text(rule)
        return _combine(cands, self.layout)

    def _lwbp_wbp(self, rule: Rule) -> list[Cand]:
        found: dict[str, tuple[Decimal, View, Num]] = {}
        for views in self.pages:
            for v in views:
                for tag, rx in (("lwbp", r"\blwbp\b"), ("wbp", r"(?<!l)\bwbp\b")):
                    m = re.search(rx, v.low)
                    if not m or tag in found:
                        continue
                    nums = [n for n in v.nums if n.start > m.end() and not n.money and (n.unit_dim in (None, "energy"))]
                    nums = [n for n in nums if not re.search(r"stand|awal|akhir", v.low[m.end():n.start])]
                    if nums:
                        n = nums[-1] if len(nums) > 1 and not nums[0].unit_dim else nums[0]
                        found[tag] = (n.value * n.unit_factor, v, n)
        if len(found) == 2:
            total = found["lwbp"][0] + found["wbp"][0]
            v = found["lwbp"][1]
            return [Cand(rule.key, plain(total), 0.82, "LWBP+WBP", v.page.number,
                         found["lwbp"][2].words + found["wbp"][2].words, f"LWBP + WBP = {plain(total)} kWh", "kWh", total)]
        return []

    # ------------------------------------------------------------------ tabel
    def tables(self) -> tuple[list[dict[str, FieldResult]], dict[str, Decimal], str]:
        """Semua tabel kandidat dikumpulkan; tabel yang sama (judul berulang di halaman lain) digabung.

        Dua tabel berbeda yang kebetulan punya kolom sejenis (mis. tabel stand meter dan tabel biaya
        di tagihan PLN) tidak digabung; yang dipilih adalah tabel dengan skor tertinggi.
        """
        self.table_keys: set[str] = set()
        best: dict | None = None
        groups: dict[tuple, dict] = {}
        for views in self.pages:
            for li, v in enumerate(views):
                hit = self._table_at(views, li)
                if not hit:
                    continue
                sig = (tuple(sorted(hit["mapping"].values())), hit["head"])
                g = groups.setdefault(sig, {"rows": [], "totals": {}, "score": 0.0, "pages": set(),
                                            "keys": set(hit["mapping"].values())})
                g["rows"].extend(hit["rows"])
                g["totals"].update(hit["totals"])
                g["score"] += hit["score"]
                g["pages"].add(v.page.number)
        prim = self.tr.primary
        for g in groups.values():
            if prim and prim.key in g["totals"]:
                tot = g["totals"][prim.key]
                s = sum((Decimal(r[prim.key].value) for r in g["rows"] if prim.key in r), Decimal(0))
                if tot and abs(s - tot) / tot <= Decimal("0.005"):
                    g["score"] += 2.5  # baris tabel cocok dengan baris TOTAL-nya
        for g in groups.values():
            if g["rows"] and (best is None or g["score"] > best["score"]):
                best = g
        if not best:
            return [], {}, ""
        self.table_keys = best["keys"]
        desc = f"tabel ({len(best['rows'])} baris" + (f", {len(best['pages'])} halaman" if len(best["pages"]) > 1 else "") + ")"
        return best["rows"], best["totals"], desc

    def _map_header(self, v: View) -> dict[int, str]:
        mapping: dict[int, tuple[str, float, int]] = {}
        num_best: dict[int, tuple[str, float, int]] = {}
        for si in range(len(v.line.segments)):
            st = v.seg_text(si).lower()
            if sum(c.isdigit() for c in st) > len(st) * 0.4 or len(st) > 60:
                continue
            if self._is_value(st):
                continue  # "Biosolar B40", "Urea", "Gambut" adalah isi sel, bukan judul kolom
            for rule in self.rules:
                if rule.row_label:
                    # mis. kolom "COD Inlet (mg/L)" pada tabel log bulanan
                    if re.search(rule.row_label, st) and rule.col_label and re.search(rule.col_label, st):
                        sc = 1.2
                        if si not in mapping or sc > mapping[si][1]:
                            mapping[si] = (rule.key, sc, len(st))
                    continue
                for strength, rx in ((1.0, _rx(rule.anchors)), (0.6, _rx(rule.weak))):
                    m = rx.search(st) if rx else None
                    if not m:
                        continue
                    if rule.kind == "number" and MONEY_HEADER_RE.search(st) and not _inherited_unit(st):
                        continue
                    sc = strength + 0.01 * len(m.group(0))
                    if rule.avoid and _rx(rule.avoid).search(st):
                        sc -= 0.5  # mis. kolom "LWBP (kWh)" bukan kolom total kWh
                    if rule.kind == "number" and (si not in num_best or sc > num_best[si][1]):
                        num_best[si] = (rule.key, sc, m.end() - m.start())
                    if si not in mapping or sc > mapping[si][1]:
                        mapping[si] = (rule.key, sc, m.end() - m.start())
                    break
            # judul bersatuan ("SEE Pemasok (t CO2e/t)") → kolom angka, walau kata "pemasok" cocok dengan kolom nama
            cur = mapping.get(si)
            if cur and si in num_best and self._rule(cur[0]).kind != "number" and re.search(r"\(.+\)|/", st):
                mapping[si] = num_best[si]
        # kolom matriks tanpa label arah yang jelas ("COD 1 (mg/L)" hasil OCR dari "COD Inlet"): bila pasangan arahnya
        # sudah ada (kolom "COD Outlet"), kolom ini adalah arah lainnya
        for si in range(len(v.line.segments)):
            if si in mapping:
                continue
            st = v.seg_text(si).lower()
            for rule in self.rules:
                if not (rule.row_label and rule.col_label) or not re.search(rule.row_label, st):
                    continue
                twin = next((r for r in self.rules if r is not rule and r.row_label == rule.row_label and r.col_label), None)
                if twin and any(k == twin.key for k, *_ in mapping.values()) and not any(
                        k == rule.key for k, *_ in mapping.values()) and not (twin.col_label and re.search(twin.col_label, st)):
                    mapping[si] = (rule.key, 0.9, len(st))
                    break
        # satu rule hanya untuk satu kolom: ambil kolom terkuat (yang ber-satuan didahulukan nanti)
        by_rule: dict[str, list[int]] = {}
        for si, (k, sc, _) in mapping.items():
            by_rule.setdefault(k, []).append(si)
        out = {}
        for k, cols in by_rule.items():
            cols.sort(key=lambda si: (-(_inherited_unit(v.seg_text(si)) is not None), -mapping[si][1]))
            out[cols[0]] = k
        return out

    def _is_value(self, cell: str) -> bool:
        cell = cell.strip()
        for r in self.rules:
            if r.kind == "enum" and r.values:
                m = re.search(r.values, cell, re.I)
                if m and len(m.group(0)) >= len(cell) * 0.6:
                    return True
        return False

    def _merged_header(self, views: list[View], li: int) -> tuple[View, int]:
        """Kepala tabel bertingkat → satu kepala virtual.

        Judul kolom sering terbungkus dua baris ("Jumlah" / "(kg)") dan sel yang ditengahkan secara vertikal
        ("Total (Rp)") muncul sebagai baris tersendiri di antaranya. Baris lanjutan (tanpa angka, rapat di bawah
        judul) digabung ke kolom yang bertumpuk; bagian yang tidak bertumpuk menjadi kolom baru.
        """
        h = views[li]
        if h.kind not in ("pdf", "image"):
            return h, li
        cols = [list(sg.words) for sg in h.line.segments]
        last, y1 = li, h.line.y1
        lh = max(h.line.y1 - h.line.y0, 1e-6)
        for j in range(li + 1, min(li + 4, len(views))):
            v = views[j]
            if v.line.y0 - y1 > lh * 0.9:
                break
            if any(not n.year_ctx for n in v.nums) or any(len(sg.text) > 40 for sg in v.line.segments):
                break
            for sg in v.line.segments:
                ov = [(min(max(w.x1 for w in c), sg.x1) - max(min(w.x0 for w in c), sg.x0), i) for i, c in enumerate(cols)]
                best = max(ov) if ov else (0, -1)
                if best[0] > 0:
                    cols[best[1]].extend(sg.words)
                else:
                    cols.append(list(sg.words))
            last, y1 = j, max(y1, v.line.y1)
        if last == li:
            return h, li
        cols.sort(key=lambda c: min(w.x0 for w in c))
        segs = [Segment(self._rejoin(sorted(c, key=lambda w: (round(w.y0 / lh), w.x0)), lh)) for c in cols]
        return _build_view(h.page, Line(h.line.page, h.line.index, segs), self.style), last

    def _rejoin(self, words: list[Word], lh: float) -> list[Word]:
        """Kata judul yang terbelah di kolom sempit ("Kuanti" / "tas") disambung kembali, tetapi hanya bila
        bentuk sambungannya cocok dengan label yang dikenal dan bentuk berspasinya tidak."""
        if len(words) < 2 or not self._any_anchor:
            return words
        out = [words[0]]
        for w in words[1:]:
            p = out[-1]
            new_line = w.y0 - p.y0 > lh * 0.5
            if new_line and re.fullmatch(r"[A-Za-z]{2,}[/-]?", p.text) and re.fullmatch(r"[a-z]{1,}\W*", w.text):
                spaced = " ".join(x.text for x in out) + " " + w.text
                joined = " ".join(x.text for x in out[:-1] + [Word(p.text + w.text, 0, 0, 0, 0)])
                if self._any_anchor.search(joined.lower()) and not self._any_anchor.search(spaced.lower()):
                    out[-1] = Word(p.text + w.text, min(p.x0, w.x0), p.y0, max(p.x1, w.x1), w.y1, min(p.conf, w.conf))
                    continue
            out.append(w)
        return out

    def _column_bands(self, h: View) -> list[tuple[float, float]]:
        """Rentang x tiap kolom. Bila tabel bergaris, kolom = ruang di antara dua garis sel yang mengapit judul
        kolom (angka rata kanan di kolom lebar tetap masuk kolomnya, walau jauh dari teks judul)."""
        heads = [(sg.x0, sg.x1) for sg in h.line.segments]
        rules = h.page.rules
        if not rules or h.kind == "sheet":
            return heads
        cy = (h.line.y0 + h.line.y1) / 2
        xs = sorted({round(x, 1) for x, a, b in rules if a - 2 <= cy <= b + 2})
        if len(xs) < 2:
            return heads
        out = []
        real = []  # judul sungguhan; bintik OCR ("1", "|") di baris judul tidak ikut menentukan kolom
        for si, (x0, x1) in enumerate(heads):
            left = max((x for x in xs if x <= x0 + 1), default=None)
            right = min((x for x in xs if x >= x1 - 1), default=None)
            out.append((left, right) if left is not None and right is not None else (x0, x1))
            if re.search(r"[A-Za-z]{2,}", h.seg_text(si)):
                real.append(out[-1])
            else:
                out[-1] = (x0, x1)
        # dua judul di antara garis yang sama (garis tidak terdeteksi) → kembali ke rentang teks judul
        if len(set(real)) < len(real):
            return heads
        return out

    def _table_at(self, views: list[View], li: int) -> dict | None:
        h, head_end = self._merged_header(views, li)
        if len(h.line.segments) < 2:
            return None
        # angka di dalam kurung pada judul kolom adalah keterangan, bukan nilai: "Jumlah Zak (50 kg)"
        def in_label(n: Num) -> bool:
            return bool(re.search(r"\([^()]*$", h.text[:n.start])) and re.search(r"[A-Za-z]{2,}", h.seg_text(n.seg)) is not None
        hnums = [n for n in h.nums if not in_label(n)]
        if any(n.unit_dim for n in hnums) or sum(1 for i in range(len(h.line.segments))
                                                 if re.search(r"[a-zA-Z]{2,}", h.seg_text(i))) < 2:
            return None  # baris berisi nilai, bukan judul kolom
        if sum(1 for n in hnums if not n.year_ctx) > len(h.line.segments) // 2:
            return None
        mapping = self._map_header(h)
        numeric = [k for k in mapping.values() if (r := self._rule(k)) and r.kind == "number"]
        if not numeric:
            return None
        if head_end > li and not self._map_header(views[li]):
            # baris atas (mis. "Afdeling | Semester") tidak menyumbang kolom apa pun, sedangkan baris di bawahnya
            # sudah judul tabel lengkap: tabel itu dibaca dari baris bawah, pita kolomnya tidak boleh tergeser
            below = self._map_header(views[li + 1])
            if any((r := self._rule(k)) and r.kind == "number" for k in below.values()):
                return None
        if len(mapping) < 2 and len(h.line.segments) < 3:
            return None
        heads = self._column_bands(h)
        units: dict[int, tuple[str, Decimal, str] | None] = {si: _inherited_unit(h.seg_text(si)) for si in range(len(heads))}
        unit_col = next((si for si in range(len(heads)) if re.fullmatch(r"\s*(satuan|unit|uom|sat\.?)\s*", h.seg_text(si).lower())), None)
        kind = h.kind

        def band(x0: float, x1: float) -> int:
            def key(i: int):
                a, b = heads[i]
                if kind == "sheet":
                    return (0 if int(a) <= x0 < max(b, a + 1) else 1, abs(a - x0))
                ov = min(b, x1) - max(a, x0)
                dist = 0 if ov > 0 else min(abs(x0 - b), abs(a - x1))
                return (-max(ov, 0), dist, abs(a - x0))
            return min(range(len(heads)), key=key)

        rows, totals = [], {}
        start = head_end + 1
        if start < len(views):
            sub = views[start]
            cells = self._cells(sub, band, len(heads))
            nonempty = [c for c in cells if c[0].strip()]
            if nonempty and all(UNIT_ONLY_RE.match(c[0].strip()) for c in nonempty):
                for i, (t, _) in enumerate(cells):
                    inf = unit_info(t) if t.strip() else None
                    if inf and not units.get(i):
                        units[i] = (inf[0], inf[1], t.strip("()[] "))
                start += 1
        gap_limit = 2 if h.kind == "sheet" else None
        prev_y = h.line.y1
        med_h = (h.line.y1 - h.line.y0) or 1
        misses = 0
        head_norm = re.sub(r"\W+", " ", h.low).strip()
        text_cols = [si for si, k in mapping.items() if (r := self._rule(k)) and r.kind in ("text", "enum")]
        row_views: list[int] = []          # indeks baris dokumen untuk setiap item
        loose: list[int] = []              # baris tanpa angka di dalam tabel (teks sel yang terbungkus)
        pending_total = False              # label "TOTAL" berdiri sendiri; angka totalnya di baris berikutnya
        label_cols = max(1, min(2, len(heads) - 1))
        for j in range(start, len(views)):
            r = views[j]
            gap = r.line.y0 - prev_y
            if (gap_limit is not None and gap > gap_limit) or (gap_limit is None and gap > med_h * 4):
                break
            prev_y = r.line.y1
            cells = self._cells(r, band, len(heads))
            first = next((t for t, _ in cells if t.strip()), "")
            real_nums = [n for n in r.nums if not n.year_ctx]
            if len(r.line.segments) == 1 < len(heads) and len(re.findall(r"[A-Za-z]{2,}", r.text)) >= 6:
                # catatan kaki / keterangan metode melebar melintasi banyak kolom; teks sel yang terbungkus
                # ("Kemasan Bekas B3 (Jerigen/Drum Oli & Bahan") tetap di dalam satu-dua kolom
                ws = r.line.segments[0].words
                x0, x1 = min(w.x0 for w in ws), max(w.x1 for w in ws)
                spans = sum(1 for a, b in heads if min(b, x1) - max(a, x0) > 0)
                if kind == "sheet" or spans >= 3 or len(r.text) > 70:
                    break
            if not real_nums:
                if re.sub(r"\W+", " ", r.low).strip() == head_norm:
                    continue  # judul kolom berulang (tabel bersambung)
                if TOTAL_RE.match(first) and not SKIP_ROW_RE.match(first):
                    pending_total = True
                    continue
                alpha_segs = sum(1 for i in range(len(r.line.segments)) if re.search(r"[a-zA-Z]{2,}", r.seg_text(i)))
                if alpha_segs >= 3 and alpha_segs >= len(heads) - 2:
                    break  # judul tabel lain dimulai
                misses += 1
                if misses >= 3:
                    break
                loose.append(j)
                continue
            unlabeled = not any(re.search(r"[A-Za-z]{2,}", t) for t, _ in cells[:label_cols])
            nxt = views[j + 1] if j + 1 < len(views) else None
            total_below = bool(unlabeled and nxt and nxt.line.y0 - r.line.y1 < med_h * 0.9
                               and not any(not n.year_ctx for n in nxt.nums) and TOTAL_RE.match(nxt.text.strip()))
            if (TOTAL_RE.match(first) and not SKIP_ROW_RE.match(first)) or (pending_total and unlabeled) or total_below:
                item = self._row_item(mapping, r, cells, units, unit_col, h)
                for k, fr in item.items():
                    if self._rule(k).kind == "number":
                        totals[k] = Decimal(fr.value)
                break
            if re.sub(r"\W+", " ", r.low).strip() == head_norm:
                continue
            misses = 0
            if SKIP_ROW_RE.match(first):
                continue
            item = self._row_item(mapping, r, cells, units, unit_col, h)
            prim = self.tr.primary
            if prim and prim.key in mapping.values() and prim.key not in item:
                continue
            self._row_enum(item, r)
            self._row_enums_own(item, r, cells, mapping)
            if item:
                rows.append(item)
                row_views.append(j)
        # baris total tanpa label "TOTAL" ("Luas HGU | 4.759,7 | 100,0"): nilai utamanya = jumlah semua baris di atasnya
        prim = self.tr.primary
        if prim and len(rows) >= 3 and all(prim.key in r for r in rows) and not totals:
            last = Decimal(rows[-1][prim.key].value)
            rest = sum((Decimal(r[prim.key].value) for r in rows[:-1]), Decimal(0))
            if last and abs(last - rest) <= last * Decimal("0.002"):
                totals[prim.key] = last
                rows.pop()
                row_views.pop()
        if text_cols and loose and rows:
            self._attach_wrapped(views, rows, row_views, loose, text_cols, mapping, band, len(heads), h)
        if not rows:
            return None
        if len(rows) == 1 and len(rows[0]) < 2:
            # satu baris dengan satu angka hanya diterima bila itu field utama di kolom bersatuan eksplisit,
            # mis. tagihan air "Uraian | Volume (m3) | NPA (Rp/m3)" dengan satu baris pengambilan
            prim = self.tr.primary
            col = next((si for si, k in mapping.items() if prim and k == prim.key), None)
            if not (prim and prim.key in rows[0] and col is not None and _inherited_unit(h.seg_text(col))):
                return None
        if self._label_column(rows, text_cols, mapping):
            return None
        score = len(mapping) + 0.5 * len(rows) + (1 if self.tr.primary and self.tr.primary.key in mapping.values() else 0)
        return {"mapping": mapping, "rows": rows, "totals": totals, "score": score, "head": head_norm}

    def _row_enums_own(self, item: dict[str, FieldResult], r: View, cells, mapping: dict[int, str]) -> None:
        """Jenis yang tertulis di LABEL baris sendiri ("Areal tertanam - gambut", "Solar genset") untuk field enum
        yang tidak punya kolom: lebih kuat daripada nilai yang nanti disalin dari bagian lain dokumen."""
        label = " ".join(t for i, (t, _) in enumerate(cells) if i not in mapping and t.strip())
        for rule in self.rules:
            if rule.kind != "enum" or not rule.values or rule.key in item or not rule.item:
                continue
            if rule.key in mapping.values():
                continue
            m = re.search(rule.values, label, re.I)
            if m:
                item[rule.key] = FieldResult(rule.key, re.sub(r"\s+", " ", m.group(0)).strip(), "", 0.84, r.text[:220],
                                             r.page.number, self.layout.bbox(r.page.number, r.line.words), "label baris")

    def _row_enum(self, item: dict[str, FieldResult], r: View) -> None:
        """Tabel tanpa kolom jenis (mis. kolom "Product" tak dikenal): jenis dicari di teks baris itu sendiri,
        bukan disalin dari bagian lain dokumen (tiap baris bisa berbeda jenis: Urea, MOP, NPK)."""
        key = self.tr.item_enum
        rule = self.tr.get(key) if key else None
        if not rule or key in item or not rule.values:
            return
        m = re.search(rule.values, r.text, re.I)
        if m:
            item[key] = FieldResult(key, re.sub(r"\s+", " ", m.group(0)).strip(), "", 0.86, r.text[:220], r.page.number,
                                    self.layout.bbox(r.page.number, r.words_in(m.start(), m.end())), "baris tabel")

    def _label_column(self, rows: list[dict[str, FieldResult]], text_cols: list[int], mapping: dict[int, str]) -> bool:
        """Kolom teks yang isinya label field lain ("Konsumsi BBM", "Jarak tempuh", "Kuantitas dikirim") berarti
        blok label–nilai, bukan tabel: setiap baris punya arti sendiri dan tidak boleh jadi item terpisah."""
        others = [r for r in self.rules if r.kind == "number"]
        for si in text_cols:
            key = mapping[si]
            vals = [it[key].value.lower() for it in rows if key in it]
            if len(vals) < 2:
                continue
            hits = sum(1 for v in vals if any((rx := _rx(r.anchors)) and rx.search(v) for r in others))
            if hits >= max(2, len(vals) * 0.5):
                return True
        return False

    def _row_item(self, mapping, r: View, cells, units, unit_col, h: View) -> dict[str, FieldResult]:
        item: dict[str, FieldResult] = {}
        label = " ".join(t for t, _ in cells[:2]).lower()
        for si, key in mapping.items():
            rule = self._rule(key)
            text, words = cells[si]
            if not text.strip():
                continue
            if rule.kind == "number" and rule.row_reject and _rx(rule.row_reject).search(label):
                continue  # mis. baris kVArh pada kolom kWh
            fr = self._cell_value(rule, r, text, words, units.get(si),
                                  cells[unit_col][0] if unit_col is not None else "", h)
            if fr:
                item[key] = fr
        return item

    def _attach_wrapped(self, views, rows, row_views, loose, text_cols, mapping, band, n, h: View) -> None:
        """Teks sel yang terbungkus ke baris di atas/bawah angka ditempelkan ke baris terdekat."""
        extra: dict[tuple[int, int], list[tuple[float, str, list[Word]]]] = {}
        # lebar nyata setiap kolom teks, dipelajari dari isi baris data (judul kolom sering lebih sempit)
        extent: dict[int, tuple[float, float]] = {}
        for k in row_views:
            cells = self._cells(views[k], band, n)
            for si in text_cols:
                ws = cells[si][1]
                if ws:
                    a, b = extent.get(si, (min(w.x0 for w in ws), max(w.x1 for w in ws)))
                    extent[si] = (min(a, min(w.x0 for w in ws)), max(b, max(w.x1 for w in ws)))
        for j in loose:
            lv = views[j]
            if re.match(r"\s*(catatan|keterangan|ket\.|note|notes|remarks?)\s*:", lv.text, re.I):
                continue  # catatan di bawah tabel, bukan lanjutan sel
            cy = (lv.line.y0 + lv.line.y1) / 2
            nearest = min(range(len(rows)), key=lambda k: abs((views[row_views[k]].line.y0 + views[row_views[k]].line.y1) / 2 - cy))
            rv = views[row_views[nearest]]
            if abs((rv.line.y0 + rv.line.y1) / 2 - cy) > (rv.line.y1 - rv.line.y0 or 1) * 2.6:
                continue
            for gi, seg in enumerate(lv.line.segments):
                best_si, best_ov = None, 0.0
                for si in text_cols:
                    a, b = extent.get(si, h.seg_range(si) if si < len(h.line.segments) else (0.0, 0.0))
                    ov = min(b, seg.x1) - max(a, seg.x0)
                    if ov > best_ov:
                        best_si, best_ov = si, ov
                if best_si is None:
                    continue
                # potongan sel terbungkus muat di dalam kolomnya; kalimat catatan selebar halaman di bawah tabel bukan
                a, b = extent.get(best_si, h.seg_range(best_si) if best_si < len(h.line.segments) else (0.0, 0.0))
                if b > a and (seg.x1 - seg.x0) > (b - a) * 1.6 + 4:
                    continue
                a0, b0 = lv.seg_spans[gi]
                extra.setdefault((nearest, best_si), []).append((cy, lv.text[a0:b0].strip(), list(seg.words)))
        for (k, si), parts in extra.items():
            rv = views[row_views[k]]
            key = mapping[si]
            rule = self._rule(key)
            cur = rows[k].get(key)
            cells = self._cells(rv, band, n)
            own_text, own_words = cells[si]
            pieces = [(p[0], p[1], p[2]) for p in parts]
            if own_text.strip():
                pieces.append(((rv.line.y0 + rv.line.y1) / 2, own_text.strip(), own_words))
            pieces.sort(key=lambda p: p[0])
            text = re.sub(r"\s+", " ", " ".join(p[1] for p in pieces)).strip()
            words = [w for p in pieces for w in p[2]]
            fr = self._cell_value(rule, rv, text, words, None, "", h)
            if fr and (cur is None or len(fr.value) > len(cur.value)):
                fr.method = "tabel (sel terbungkus)"
                rows[k][key] = fr

    def _cells(self, v: View, band, n: int) -> list[tuple[str, list[Word]]]:
        """Tetapkan setiap segmen baris ke kolom judul; segmen berisi ≥2 angka dipecah per kata."""
        cells: list[list[tuple[int, Word, str]]] = [[] for _ in range(n)]
        if v.kind == "text" and len(v.line.segments) == n > 1:
            # teks berpemisah TAB/spasi: posisi karakter sering tidak rata dengan judul, urutan sel yang dipakai
            for s, e, w, sg in v.spans:
                cells[sg].append((s, w, v.text[s:e]))
            return [(" ".join(t for _, _, t in c), [w for _, w, _ in c]) for c in cells]
        for si, seg in enumerate(v.line.segments):
            toks = [(s, w, v.text[s:e]) for s, e, w, sg in v.spans if sg == si]
            numeric = [t for t in toks if re.fullmatch(r"[\d.,]+", t[2])]
            col = band(seg.x0, seg.x1)
            if len(numeric) >= 2:
                per = {band(w.x0, w.x1) for _, w, _ in numeric}
                if len(per) > 1:
                    for t in toks:
                        cells[band(t[1].x0, t[1].x1)].append(t)
                    continue
            cells[col].extend(toks)
        return [(" ".join(t for _, _, t in c), [w for _, w, _ in c]) for c in cells]

    def _cell_value(self, rule: Rule, v: View, text: str, words: list[Word], col_unit, unit_cell: str, header: View):
        if rule.kind == "number":
            cell_nums = [n for n in v.nums if any(w in words for w in n.words)]
            inherited = col_unit
            if unit_cell.strip():
                inf = unit_info(unit_cell)
                if inf:
                    inherited = (inf[0], inf[1], unit_cell.strip())
            for n in cell_nums:
                conv = _convert(rule, n, inherited)
                if conv:
                    val, f, ul = conv
                    conf = 0.95 * f * _ocr_factor(n.words)
                    return FieldResult(rule.key, plain(val), rule.unit or ul, round(min(conf, 0.99), 2),
                                       f"{header.text}  ↓  {v.text}"[:220], v.page.number,
                                       self.layout.bbox(v.page.number, n.words), "tabel")
            return None
        if rule.kind == "month":
            found = months_in(text)
            if not found:
                return None
            yr, mon = found[0]
            return FieldResult(rule.key, f"{yr:04d}-{mon:02d}", "", 0.93, f"{header.text}  ↓  {v.text}"[:220],
                               v.page.number, self.layout.bbox(v.page.number, words), "tabel")
        val = text.strip(" :-–")
        matched = bool(rule.values and re.search(rule.values, text, re.I))
        if rule.values and rule.kind != "enum" and matched:
            val = re.search(rule.values, text, re.I).group(0)
        # kolom jenis (enum): simpan nama lengkap seperti tertulis di dokumen, mis. "Oli Bekas (Minyak Pelumas Bekas)"
        if not val:
            return None
        return FieldResult(rule.key, re.sub(r"\s+", " ", val)[:120], "", 0.92 if matched else 0.8,
                           f"{header.text}  ↓  {v.text}"[:220], v.page.number, self.layout.bbox(v.page.number, words), "tabel")

    def _rule(self, key: str) -> Rule | None:
        return next((r for r in self.rules if r.key == key), None)

    # ------------------------------------------------------------------ item per baris (tanpa tabel)
    def line_items(self) -> tuple[list[dict[str, FieldResult]], dict[str, Decimal]]:
        if not self.tr.item_enum or not self.tr.primary:
            return [], {}
        enum_rule, prim = self.tr.get(self.tr.item_enum), self.tr.primary
        rx = re.compile(enum_rule.values, re.I)
        rows, totals = [], {}
        for views in self.pages:
            for v in views:
                m = rx.search(v.text)
                nums = [n for n in v.nums if n.start > (m.end() if m else 0)]
                conv = None
                for n in nums:
                    if n.unit_dim and _convert(prim, n, None):
                        conv = (n, _convert(prim, n, None))
                        break
                if not conv:
                    continue
                n, (val, f, ul) = conv
                fr = FieldResult(prim.key, plain(val), prim.unit, round(min(0.9 * f * _ocr_factor(n.words), 0.99), 2), v.text,
                                 v.page.number, self.layout.bbox(v.page.number, n.words), "baris")
                if TOTAL_WORD_RE.search(v.low) and not m:
                    totals[prim.key] = val
                    continue
                if not m:
                    continue
                item = {prim.key: fr, enum_rule.key: FieldResult(
                    enum_rule.key, re.sub(r"\s+", " ", m.group(0)).strip(), "", 0.9, v.text, v.page.number,
                    self.layout.bbox(v.page.number, v.words_in(m.start(), m.end())), "baris")}
                rows.append(item)
        if len(rows) < 2:
            return [], {}
        return rows, totals

    # ------------------------------------------------------------------ utama
    def run(self) -> ExtractionResult:
        notes = list(self.layout.warnings)
        rows, totals, desc = self.tables()
        mode = "tabel" if rows else ""
        if rows and self.tr.collapse_without and self.tr.collapse_without not in self.table_keys:
            rows, note = self._collapse(rows, totals)
            if note:
                notes.append(note)
                desc = ""
        if not rows:
            rows, totals = self.line_items()
            mode = "item" if rows else ""
        single = not rows
        doc_level: dict[str, FieldResult] = {}
        for rule in self.rules:
            if not single and all(rule.key in r for r in rows):
                continue
            fr = self.field(rule)
            if fr:
                doc_level[rule.key] = fr
        if single:
            items = [doc_level] if doc_level else []
            mode = "kunci-nilai" if doc_level else "kosong"
        else:
            items = rows
            if desc:
                notes.append(f"Data dibaca dari {desc}.")
            elif mode == "item":
                notes.append(f"Ditemukan {len(rows)} item pada dokumen.")
            for key, fr in doc_level.items():
                rule = self._rule(key)
                if not rule.item:
                    items[0].setdefault(key, fr)
                    continue
                if rule.kind == "number" and rule.primary:
                    continue
                if key in getattr(self, "table_keys", set()):
                    continue  # kolomnya ada di tabel tetapi sel kosong → jangan diisi dari bagian lain
                if key in ROW_IDENTITY and len(items) > 1:
                    continue  # satu kode blok/bulan untuk banyak baris pasti salah; biarkan kosong untuk diisi manual
                if key == self.tr.item_enum and len(items) > 1 and self._distinct_enums(rule) > 1:
                    continue  # dokumen menyebut beberapa jenis: satu jenis untuk semua baris pasti salah
                if key in ADDITIVE and len(items) > 1:
                    # kuantitas tingkat dokumen (biasanya baris TOTAL) disalin ke n baris = terhitung n kali
                    notes.append(f"{field_label(self.tr.code, key)}: angka {_fmt_id(Decimal(fr.value))} di luar tabel tidak dibagikan ke "
                                 f"{len(items)} baris. Isi manual bila memang milik baris tertentu.")
                    continue
                for it in items:
                    if key not in it:
                        it[key] = FieldResult(fr.key, fr.value, fr.unit, round(fr.confidence * 0.92, 2), fr.snippet, fr.page,
                                              fr.bbox, fr.method + "+dokumen", fr.alternatives)
            prim = self.tr.primary
            if prim and prim.key in totals:
                s = sum((Decimal(it[prim.key].value) for it in items if prim.key in it), Decimal(0))
                t = totals[prim.key]
                if t and abs(s - t) / t > Decimal("0.005"):
                    notes.append(f"Jumlah baris ({_fmt_id(s)} {prim.unit}) berbeda dengan total dokumen ({_fmt_id(t)} {prim.unit}). "
                                 "Periksa baris yang terlewat.")
                    for it in items:
                        if prim.key in it:
                            it[prim.key].confidence = round(it[prim.key].confidence * 0.8, 2)
                elif len(items) > 1:
                    notes.append(f"Total baris cocok dengan total dokumen ({_fmt_id(t)} {prim.unit}).")
        self._post(items, notes)
        meta = document_meta(self.layout)
        return ExtractionResult(items, notes, meta, mode)

    def _distinct_enums(self, rule: Rule) -> int:
        rx = re.compile(rule.values, re.I)
        return len({re.sub(r"\W+", "", m.group(0).lower()) for m in rx.finditer(self.layout.text)})

    def _collapse(self, rows: list[dict[str, FieldResult]], totals: dict[str, Decimal]) -> tuple[list, str]:
        """Blok dalam satu dokumen (LWBP + WBP) → satu item; total dokumen dipakai bila tersedia."""
        prim = self.tr.primary
        if not prim or len(rows) < 2:
            return rows, ""
        vals = [r[prim.key] for r in rows if prim.key in r]
        if not vals:
            return rows, ""
        s = sum((Decimal(f.value) for f in vals), Decimal(0))
        tot = totals.get(prim.key)
        use = tot if tot else s
        parts = " + ".join(_fmt_id(Decimal(f.value)) for f in vals)
        match = bool(tot) and abs(s - tot) <= max(abs(tot) * Decimal("0.005"), Decimal("0.5"))
        conf = min(0.97, max(f.confidence for f in vals) + (0.08 if match else -0.1))
        words_bbox = vals[0].bbox
        merged = dict(rows[0])
        merged[prim.key] = FieldResult(prim.key, plain(use), prim.unit, round(conf, 2),
                                       f"{parts} = {_fmt_id(s)} {prim.unit}" + (" (cocok dengan baris TOTAL)" if match else ""),
                                       vals[0].page, words_bbox, "tabel+total" if tot else "tabel+jumlah",
                                       [{"value": plain(s), "unit": prim.unit, "confidence": 0.6, "snippet": f"Jumlah baris: {parts}",
                                         "page": vals[0].page, "bbox": words_bbox, "method": "jumlah baris"}] if tot and not match else [])
        note = (f"{len(vals)} blok dalam satu dokumen dijumlahkan menjadi satu tagihan ({parts} = {_fmt_id(use)} {prim.unit})."
                if match or not tot else
                f"Total dokumen {_fmt_id(tot)} {prim.unit} dipakai; jumlah blok {_fmt_id(s)} berbeda. Periksa angkanya.")
        return [merged], note

    def _post(self, items: list[dict[str, FieldResult]], notes: list[str]) -> None:
        for it in items:
            tr = it.get("treatment")
            if tr and re.fullmatch(r"pengumpul(?:an)?(?:\s*berizin)?", tr.value.strip(), re.I):
                tr.value = "Diserahkan ke pengumpul berizin"
        for it in items:
            bl = it.get("block")
            if bl:
                bl.value = re.sub(r"(?<=[A-Z])O(?=\d)|(?<=\d)O", "0", bl.value.upper().replace(" ", ""))
        for it in items:
            ft = it.get("fuel_type")
            if ft:
                v = re.sub(r"b[i1l!]o\s*-?\s*s[o0]lar", "Biosolar", ft.value, flags=re.I)
                v = re.sub(r"\bb\s?(\d{2})\b", lambda m: "B" + m.group(1), v, flags=re.I)
                ft.value = re.sub(r"\s+", " ", v).strip()
        if self.tr.code == "pupuk":
            for it in items:
                ft = it.get("fertilizer_type")
                if not ft:
                    continue
                cur = it.get("n_content_pct")
                # kadar N di nama pupuk baris itu sendiri ("NPK 15-15-15", "Urea 46% N") lebih kuat daripada angka
                # yang disalin dari bagian lain dokumen (mis. jumlah zak di sebelah label "% N")
                own = NPK_GRADE_RE.search(ft.value) or N_PCT_RE.search(ft.value)
                if cur and not (own and ("dokumen" in cur.method or Decimal(cur.value) != Decimal(own.group(1).replace(",", ".")))):
                    continue
                m = own or NPK_GRADE_RE.search(ft.snippet)
                val = None
                if m:
                    val, conf, why = Decimal(m.group(1).replace(",", ".")), 0.9 if own else 0.85, "dari nama/grade pupuk"
                else:
                    for rx, n in N_STANDARD:
                        if rx.search(ft.value):
                            val, conf, why = n, 0.75, "kadar N standar"
                            break
                if val is not None:
                    it["n_content_pct"] = FieldResult("n_content_pct", plain(val), "%", conf, f"{ft.value} → {why}",
                                                      ft.page, ft.bbox, why)
            for it in items:
                mk = it.get("mass_kg")
                if mk and mk.method != "tabel" and re.search(r"sak|karung|zak|bag", mk.snippet, re.I):
                    notes.append("Satuan sak/karung dikonversi dengan asumsi 50 kg per sak. Koreksi bila berbeda.")
                    break


N_PCT_RE = re.compile(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*%\s*N\b", re.I)


def _type_rules(type_code: str) -> TypeRules | None:
    return RULES.get(type_code)


def extract(layout: DocLayout, type_code: str, products: list[tuple[str, str]] | None = None) -> ExtractionResult:
    tr = _type_rules(type_code)
    if not tr:
        return ExtractionResult([], [f"Kategori {type_code} tidak dikenal"], {}, "kosong")
    extra = []
    if type_code == "produksi":
        for code, name in products or []:
            if code.upper() not in ("CPO", "PKO"):
                extra.append(product_rule(code, name))
    if type_code == "material":
        sup = supply_document(layout)
        if sup is not None:
            return sup
    ex = Extractor(layout, tr, extra)
    res = ex.run()
    # produk tambahan → product_code / product_t (struktur katalog). Satu dokumen bisa memuat beberapa produk
    # (mis. HRC dan wire rod): produk pertama mengisi baris itu, produk berikutnya menjadi baris baru.
    if extra:
        items_out = []
        for it in res.items:
            found = [(r, it.pop(r.key)) for r in extra if r.key in it]
            more = []
            for i, (r, fr) in enumerate(found):
                tgt = it if i == 0 and "product_t" not in it else {}
                tgt["product_code"] = FieldResult("product_code", r.key[:-2].upper(), "", fr.confidence, fr.snippet, fr.page, fr.bbox, fr.method)
                tgt["product_t"] = FieldResult("product_t", fr.value, r.unit or "t", fr.confidence, fr.snippet, fr.page, fr.bbox, fr.method, fr.alternatives)
                if tgt is not it:
                    more.append(tgt)
            items_out += [x for x in (it, *more) if x]
        res.items = items_out
    # perusahaan tanpa produk sawit: angka "TBS/CPO/PKO" yang tertangkap hanyalah salah baca (mis. kapasitas ton/tahun)
    if type_code == "produksi" and products is not None and not any(c.upper() in ("CPO", "PKO") for c, _ in products):
        for it in res.items:
            for k in ("ffb_processed_t", "cpo_t", "pko_t"):
                it.pop(k, None)
        res.items = [it for it in res.items if it]
    if type_code == "material":
        # SEE total yang bertentangan dengan rinciannya biasanya angka lain yang salah tangkap (mis. kuantitas di bawah
        # judul "…EMISI TERTANAM…"). Rincian langsung/tidak langsung lebih spesifik, jadi total yang tidak cocok dibuang.
        for it in res.items:
            parts = [it[k].value for k in ("see_supplier_dir", "see_supplier_indir") if k in it]
            if parts and "see_supplier" in it:
                try:
                    if abs(sum(Decimal(p) for p in parts) - Decimal(it["see_supplier"].value)) > Decimal("0.01"):
                        it.pop("see_supplier")
                except (InvalidOperation, TypeError):
                    it.pop("see_supplier")
    return res


# ====================================================================== dokumen rantai pasok (pemasok TBS / bahan baku)
_SUP_COL = re.compile(r"koperasi|\bkop\b\.?|\bkud\b|kelompok\s*tani|\bkt\b|kebun\s*(?:inti|plasma)|pemasok|perorangan|petani|plasma|"
                      r"\bpt\b|\bcv\b|\bud\b|mitra|supplier|vendor|pekebun|gapoktan|agen|pengepul", re.I)
_SUP_SKIP = re.compile(r"total|jumlah|%|persen|diolah|\bolah|selisih|stok|restan|pangsa|share|rata|harga|rp\b|nilai", re.I)
_SUP_ROWHEAD = re.compile(r"^\s*(?:bulan|periode|month|tanggal|minggu|pekan|tahun|tgl)\b", re.I)
_SUP_EVIDENCE = re.compile(r"perjanjian|kontrak|master\s*data|daftar\s*pemasok|profil\s*pemasok|data\s*pemasok|"
                           r"id[\s_]*pemasok|nama[\s_]*pemasok|registrasi\s*pemasok|\bstdb\b|ketertelusuran|traceability", re.I)
_TBS_RE = re.compile(r"\btbs\b|tandan\s*buah\s*segar|fresh\s*fruit\s*bunch|\bffb\b", re.I)


def _seg_rows(page: Page) -> list[tuple[Line, list[tuple[str, float, float, list[Word]]]]]:
    out = []
    for ln in page.lines:
        cells = []
        for sg in ln.segments:
            if sg.words:
                cells.append((" ".join(w.text for w in sg.words), min(w.x0 for w in sg.words),
                              max(w.x1 for w in sg.words), sg.words))
        out.append((ln, cells))
    return out


def supply_pivot(layout: DocLayout) -> ExtractionResult | None:
    """Tabel pasokan "bulan × pemasok" (baris = bulan, kolom = pemasok): satu item per pemasok, kuantitas = jumlah
    seluruh bulan. Kolom total, persen, "TBS diolah", dan selisih diabaikan (pembanding, bukan pasokan)."""
    text = layout.text
    style = number_style(_style_text(layout))
    head_text = "\n".join(ln.text for p in layout.pages[:1] for ln in p.lines[:8]).lower()
    for page in layout.pages:
        rows = _seg_rows(page)
        for hi, (hl, head) in enumerate(rows):
            if len(head) < 3 or not _SUP_ROWHEAD.match(head[0][0]):
                continue
            # judul kolom terbungkus ("Koperasi Tani" / "Makmur"): baris tanpa angka tepat di bawah judul, tiap potongannya
            # berada di bawah satu judul kolom → teksnya disambung ke kolom itu
            head = [list(c) for c in head]
            skip = 0
            for _ln2, cells2 in rows[hi + 1:hi + 3]:
                if not cells2 or any(re.search(r"\d", t) for t, *_ in cells2):
                    break
                ok = True
                for t, a, b, ws in cells2:
                    ci = next((k for k, c in enumerate(head) if min(c[2], b) - max(c[1], a) > 0), None)
                    if ci is None:
                        ok = False
                        break
                if not ok:
                    break
                for t, a, b, ws in cells2:
                    ci = next(k for k, c in enumerate(head) if min(c[2], b) - max(c[1], a) > 0)
                    head[ci][0] += " " + t
                    head[ci][3] = head[ci][3] + ws
                skip += 1
            head = [tuple(c) for c in head]
            sup_cols = [ci for ci, c in enumerate(head) if ci > 0 and _SUP_COL.search(c[0]) and not _SUP_SKIP.search(c[0])]
            if len(sup_cols) < 2:
                continue
            ref_cols = [ci for ci, c in enumerate(head) if re.search(r"diolah|\bolah", c[0], re.I)]
            sheet = page.kind == "sheet"

            def col_of(x0: float, x1: float) -> int:
                if sheet:
                    return next((ci for ci, c in enumerate(head) if int(c[1]) == int(x0)), -1)
                cx = (x0 + x1) / 2
                return min(range(len(head)), key=lambda ci: (0 if head[ci][1] - 2 <= cx <= head[ci][2] + 2 else 1,
                                                             abs((head[ci][1] + head[ci][2]) / 2 - cx)))
            sums: dict[int, Decimal] = {ci: Decimal(0) for ci in sup_cols + ref_cols}
            words: dict[int, list[Word]] = {ci: [] for ci in sup_cols}
            months, misses = 0, 0
            for ln, cells in rows[hi + 1 + skip:]:
                if not cells:
                    continue
                first = cells[0][0]
                if TOTAL_RE.match(first) or re.match(r"^\s*(?:total|jumlah)\b", first, re.I):
                    break
                if not (months_in(first) or re.search(r"\b(?:" + MONTH_NAME_RE + r")\b", first, re.I) or re.match(r"^\s*(?:minggu|pekan|week)\s*\d", first, re.I)):
                    misses += 1
                    if misses >= 2 or months:
                        break
                    continue
                months += 1
                for txt, x0, x1, ws in cells[1:]:
                    ci = col_of(x0, x1)
                    if ci in sums:
                        v = parse_number(txt, None if sheet else style)
                        if v is not None:
                            sums[ci] += v
                            if ci in words:
                                words[ci].extend(ws)
            if months < 2 or not any(sums[ci] for ci in sup_cols):
                continue
            # satuan: judul kolom / judul dokumen (default ton; kg → ton)
            unit_src = " ".join(c[0] for c in head) + " " + head_text
            factor, unit_note = Decimal(1), "ton"
            if re.search(r"\(\s*kg\s*\)|\bkg\b|kilogram", unit_src, re.I) and not re.search(r"\bton\b|\(\s*t\s*\)", unit_src, re.I):
                factor, unit_note = Decimal("0.001"), "kg → ton"
            name = "TBS (tandan buah segar)" if _TBS_RE.search(text) else "Bahan baku"
            items = []
            for ci in sup_cols:
                q = sums[ci] * factor
                if q <= 0:
                    continue
                label = re.sub(r"\s*\((?:ton|t|kg)\)\s*$", "", head[ci][0], flags=re.I).strip()
                snip = f"{head[ci][0]}: jumlah {months} baris bulan"
                bb = layout.bbox(page.number, head[ci][3])
                items.append({
                    "material_name": FieldResult("material_name", name, "", 0.85, snip, page.number, bb, "tabel pasokan"),
                    "supplier": FieldResult("supplier", label, "", 0.9, snip, page.number, bb, "tabel pasokan"),
                    "quantity_t": FieldResult("quantity_t", plain(q), "t", 0.88, snip, page.number,
                                              layout.bbox(page.number, words[ci]) or bb, "tabel pasokan (dijumlah)"),
                })
            if not items:
                continue
            total = sum((Decimal(it["quantity_t"].value) for it in items), Decimal(0))
            notes = [f"Tabel pasokan per pemasok: {len(items)} pemasok × {months} bulan dijumlahkan "
                     f"(total {_fmt_id(total)} t, satuan {unit_note}). Kolom total, persen, dan TBS diolah tidak dihitung."]
            for ci in ref_cols:
                ref = sums[ci] * factor
                if ref:
                    diff = total - ref
                    notes.append(f"Pembanding \"{head[ci][0]}\": {_fmt_id(ref)} t; selisih pasokan {_fmt_id(diff)} t."
                                 + ("" if abs(diff) <= ref * Decimal("0.005") else " Periksa restan/stok TBS."))
            if layout.warnings:
                notes = [w for w in layout.warnings if "Rumus" not in w] + notes
            return ExtractionResult(items, notes, {}, "tabel")
    return None


def supply_document(layout: DocLayout) -> ExtractionResult | None:
    """Dokumen rantai pasok: tabel pasokan per pemasok → item per pemasok; master data pemasok / perjanjian pasokan
    → bukti ketertelusuran tanpa angka (luas kebun pemasok dan perkiraan volume kontrak BUKAN realisasi pasokan)."""
    piv = supply_pivot(layout)
    if piv is not None:
        return piv
    head = "\n".join(ln.text for p in layout.pages[:1] for ln in p.lines[:8])
    if not _SUP_EVIDENCE.search(head):
        return None
    # judul (bukan baris judul kolom tabel/CSV) sertifikat SEE / faktur / surat jalan berisi data nyata → pembacaan biasa
    titles = " ".join(ln.text for p in layout.pages[:1] for ln in p.lines[:8] if len(ln.segments) < 4)
    if re.search(r"sertifikat|emisi\s*tertanam|\bsee\b|faktur|invoice|surat\s*jalan|delivery", titles, re.I):
        return None
    kind = ("Perjanjian/kontrak pasokan" if re.search(r"perjanjian|kontrak", head, re.I) else "Daftar/master data pemasok")
    notes = [f"{kind}: disimpan sebagai bukti ketertelusuran pemasok, tanpa angka yang dihitung. "
             "Kuantitas pasokan diambil dari daftar pasokan, faktur, atau tiket timbang."]
    m = re.search(r"(?:perkiraan|estimasi|rencana|target)\s*(?:volume\s*)?pasokan\D{0,12}?([\d.,]+)\s*(ton|t\b|kg)([^.(\n]{0,24})",
                  layout.text, re.I)
    if m:
        notes.append(f"Perkiraan dalam dokumen ({m.group(1)} {m.group(2)}{m.group(3).rstrip()}) adalah rencana kontrak, "
                     "bukan realisasi, jadi tidak dimasukkan ke perhitungan.")
    if "master" in kind.lower() or "daftar" in kind.lower():
        rows = sum(1 for p in layout.pages for ln in p.lines[1:] if len(ln.segments) >= 3)
        if rows:
            notes.append(f"{rows} baris pemasok tercatat (luas kebun, sertifikasi, legalitas) sebagai data uji tuntas.")
    return ExtractionResult([], notes + [w for w in layout.warnings], {}, "bukti")


# ====================================================================== klasifikasi
@lru_cache(maxsize=1024)
def _hint_rx(pat: str) -> re.Pattern:
    # batas kata di depan: "luas" tidak boleh cocok di dalam "evaluasi"
    return re.compile(r"(?<![a-z0-9])(?:" + pat + ")", re.I)


MIN_CONTENT_SCORE = 2.0      # di bawah ini isi dokumen tidak cukup menunjukkan kategori mana pun
UNREADABLE_CHARS = 40        # teks sependek ini = isi tidak terbaca → nama berkas jadi satu-satunya petunjuk
NAME_WEIGHT, NAME_CAP = 0.35, 2.0


def content_scores(text: str, title: str = "") -> dict[str, float]:
    """Skor tiap kategori dari ISI dokumen saja. Kata di judul (baris-baris awal) dihitung dua kali."""
    body = (text or "").lower()
    head = (title or "").lower()
    scores: dict[str, float] = {}
    for code, tr in RULES.items():
        s = 0.0
        for pat, w in tr.hints:
            rx = _hint_rx(pat)
            n = len(rx.findall(body))
            if n:
                s += w * (1 + min(n - 1, 4) * 0.25)
                if head and rx.search(head):
                    s += w
        if s and head and tr.negatives and _rx(tuple(tr.negatives)).search(head):
            s *= 0.4  # judul menyatakan jenis dokumen lain (mis. "Daftar Pasokan TBS per Pemasok" bukan rekap produksi)
        if s:
            scores[code] = s
    return scores


def name_scores(filename: str) -> dict[str, float]:
    """Petunjuk dari nama berkas: bobot kecil dan dibatasi, hanya pemecah seri."""
    name = re.sub(r"\.[a-z0-9]{2,5}$", "", (filename or "").lower()).replace("_", " ").replace("-", " ")
    scores: dict[str, float] = {}
    for code, tr in RULES.items():
        s = sum(w for pat, w in tr.hints if _hint_rx(pat).search(name))
        dt = DOC_TYPE_BY_CODE.get(code)
        s += sum(0.8 for kw in (dt.keywords if dt else ()) if re.search(r"\b" + re.escape(kw) + r"\b", name))
        if s:
            scores[code] = min(s * NAME_WEIGHT, NAME_CAP)
    return scores


def classify_ranked(text: str, filename: str = "", title: str = "") -> list[tuple[str, float]]:
    """Kategori menurut isi dokumen; nama berkas hanya menggeser sedikit bila isinya seimbang.

    Mengembalikan daftar kosong bila isi terbaca tetapi tidak menunjukkan kategori apa pun
    (mis. surat undangan), supaya dokumen tidak dimasukkan ke kategori yang salah.
    """
    content = content_scores(text, title)
    names = name_scores(filename)
    readable = len(re.sub(r"\s+", "", text or "")) >= UNREADABLE_CHARS
    best_content = max(content.values(), default=0.0)
    if readable and best_content < MIN_CONTENT_SCORE:
        return []
    if not readable and not content:
        # isi tidak terbaca (foto gelap, scan kosong): tebak dari nama berkas dengan keyakinan rendah
        ranked = sorted(names.items(), key=lambda kv: kv[1], reverse=True)
        return [(c, round(min(0.45, 0.2 + 0.1 * s), 2)) for c, s in ranked]
    scores = {c: content.get(c, 0.0) + names.get(c, 0.0) for c in set(content) | set(names)}
    ranked = sorted(scores.items(), key=lambda kv: (kv[1], content.get(kv[0], 0.0)), reverse=True)
    total = sum(scores.values()) or 1
    out = []
    for i, (code, s) in enumerate(ranked):
        if i == 0:
            c = content.get(code, 0.0)
            second = ranked[1][1] if len(ranked) > 1 else 0.0
            margin = (s - second) / s if s else 0.0
            conf = min(0.99, 0.5 + 0.06 * c) * (0.7 + 0.3 * min(1.0, margin * 2))
        else:
            conf = s / total
        out.append((code, round(conf, 2)))
    return out


def layout_title(layout: DocLayout, n: int = 6) -> str:
    """Baris-baris awal halaman pertama (kop + judul dokumen)."""
    if not layout.pages:
        return ""
    return "\n".join(ln.text for ln in layout.pages[0].lines[:n])


def classify(text: str, filename: str = "") -> tuple[str | None, float]:
    r = classify_ranked(text, filename)
    return r[0] if r else (None, 0.0)


def classify_layout(layout: DocLayout, filename: str = "") -> tuple[str | None, float]:
    r = classify_ranked(layout.text, filename, layout_title(layout))
    return r[0] if r else (None, 0.0)


# ====================================================================== metadata dokumen
_ID_TOKEN = r"([A-Z0-9][A-Z0-9/\-.]{3,40}(?:\s\d{3,}(?![.,]\d))*)"
_DOCNO_RXS = [
    # (regex, skor dasar)
    (re.compile(r"(?:no\.?|nomor|nomer|number|#)\s*(?:faktur|invoice|manifest?|manifes|surat\s*jalan|do|sj|ba|bast|nota|"
                r"dokumen|struk|kwitansi|po|order)\s*[:#.]?\s*" + _ID_TOKEN, re.I), 1.0),
    (re.compile(r"(?:faktur|invoice|manifest?|manifes|surat\s*jalan|nota|kwitansi|berita\s*acara|bast|delivery\s*order)"
                r"\s*(?:no\.?|nomor|number|#)\s*[:#.]?\s*" + _ID_TOKEN, re.I), 1.0),
    (re.compile(r"^\s*(?:no\.?|nomor|nomer)\s*[:#.]?\s*" + _ID_TOKEN, re.I), 0.85),
    (re.compile(r"(?:no\.?|nomor|nomer|invoice)\s*(?:[a-z.]+\s*){0,2}[:#]\s*" + _ID_TOKEN, re.I), 0.6),
]
# nomor yang BUKAN nomor dokumen: izin, NPWP, rekening bank, telepon, polisi, pelanggan …
_DOCNO_NOT = re.compile(r"(izin|sk\b|npwp|nik\b|nib\b|telp|telepon|hp\b|fax|polisi|nopol|kode\s*pos|pelanggan|idpel|"
                        r"kontrak|akta|sertifikat|lisensi|registrasi|bank|rek\.)", re.I)
_PARTY_GOOD = re.compile(r"(pemasok|supplier|vendor|penjual|seller|pengirim|shipper|pengangkut|transporter|ekspedisi|"
                         r"penerima\s*\(?\s*pengumpul|pengumpul|pengolah|pemanfaat|laboratorium|lab\b|diterbitkan\s*oleh|"
                         r"dari|from)\s*[:\-]?", re.I)
_PARTY_BAD = re.compile(r"(penghasil|pembeli|buyer|pelanggan|customer|kepada|bill\s*to|ship\s*to|tujuan|consignee|pemesan)", re.I)
_COMPANY = re.compile(r"\b((?:PT|CV|UD|KUD|Koperasi|Perum|Perumda|PD)\.?\s+[A-Z][\w .&,'-]{1,60}?"
                      r"(?:\s*\((?:persero|tbk|perseroda|fiktif)\))?)(?=\s{2,}|\s*$|\s*[-–]\s|,\s*(?:jl|jalan)\b|\s*\(?no\b)", re.I)
_DATE_LABEL = re.compile(r"(tanggal|tgl\.?|date|tertanggal|diterbitkan)\s*(faktur|invoice|dokumen|serah|terima|kirim|"
                         r"pengiriman|cetak|surat|nota|transaksi|uji|sampling)?", re.I)


def document_meta(layout: DocLayout) -> dict:
    """Nomor dokumen, pihak penerbit/pemasok, dan tanggal — dicari dari label, di mana pun letaknya."""
    meta: dict[str, str] = {}
    views = [_build_view(p, ln) for p in layout.pages[:2] for ln in p.lines]
    if not views:
        return meta
    is_pln = bool(re.search(r"\bpln\b|tagihan\s*listrik|rekening\s*listrik", layout.text[:4000], re.I))

    # ---------- nomor dokumen (skor: pola label × posisi di halaman)
    best: tuple[float, str] | None = None
    for idx, v in enumerate(views):
        top = idx < 12
        for rx, base in _DOCNO_RXS:
            for m in rx.finditer(v.text):
                val = re.sub(r"(?<=\d)\s(?=\d)", "", m.group(1)).strip(".-/")
                if not re.search(r"\d", val) or len(val) < 4:
                    continue
                si = v.seg_at(m.start())
                ctx = v.text[max(v.seg_spans[si][0], m.start() - 24):m.start(1)]
                label_seg = v.seg_text(si - 1) if si and not re.search(r"[a-z]{3,}", ctx, re.I) else ""
                if _DOCNO_NOT.search(ctx) or _DOCNO_NOT.search(label_seg):
                    if not (is_pln and re.search(r"rekening", ctx, re.I) and not re.search(r"bank", ctx, re.I)):
                        continue
                sc = base * (1.15 if top else 1.0) * (1.1 if v.seg_at(m.start()) == 0 else 1.0)
                if best is None or sc > best[0]:
                    best = (sc, val)
    if best:
        meta["doc_number"] = best[1][:80]

    # ---------- pihak penerbit (pemasok/pengangkut/pengolah), bukan pihak kita sendiri
    party: tuple[float, str] | None = None
    for idx, v in enumerate(views):
        for si in range(len(v.line.segments)):
            seg = v.seg_text(si)
            label = seg.split(":")[0].strip() if ":" in seg else ""
            if not label and si:
                label = v.seg_text(si - 1)
            m = _COMPANY.search(seg if ":" not in seg else seg.split(":", 1)[1] + "  ")
            if not m:
                continue
            name = re.sub(r"\s+", " ", m.group(1)).strip(" ,.-")
            if len(name) < 5:
                continue
            if _PARTY_BAD.search(label):
                continue
            if _PARTY_GOOD.search(label):
                sc = 1.0 if re.search(r"pemasok|supplier|vendor|penjual|seller|pengangkut|transporter", label, re.I) else 0.9
            elif idx < 6:
                sc = 0.7  # kop surat
            else:
                sc = 0.3
            if party is None or sc > party[0]:
                party = (sc, name)
    if party:
        meta["supplier"] = party[1][:200]

    # ---------- tanggal dokumen: yang berlabel lebih dulu, lalu tanggal pertama di halaman
    def _date_in(text: str) -> str | None:
        m = re.search(r"\b(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*((?:19|20)\d{2})\b", text)
        if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(1)) <= 31:
            return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
        m = re.search(r"\b((?:19|20)\d{2})\s*-\s*(\d{2})\s*-\s*(\d{2})\b", text)
        if m and 1 <= int(m.group(2)) <= 12:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        m = re.search(r"\b(\d{1,2})\s+(" + MONTH_NAME_RE + r")\.?\s+((?:19|20)\d{2})\b", text, re.I)
        if m:
            return f"{m.group(3)}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
        return None

    labelled, first = None, None
    for v in views:
        for m in _DATE_LABEL.finditer(v.text):
            if re.search(r"jatuh\s*tempo|due|lahir|berlaku", v.text[max(0, m.start() - 14):m.end()], re.I):
                continue
            d = _date_in(v.text[m.end():m.end() + 40])
            if d:
                labelled = labelled or d
        if first is None:
            first = _date_in(v.text)
        if labelled:
            break
    if labelled or first:
        meta["doc_date"] = labelled or first
    return meta


# ====================================================================== kompatibilitas (teks polos)
@dataclass
class ExtractedText:
    text: str
    pages: list[str]
    method: str


@dataclass
class FieldCandidate:
    key: str
    value: str
    unit: str
    confidence: float
    snippet: str
    page: int | None = None


def extract_fields(type_code: str, ext: ExtractedText, product_codes: list[str] | None = None) -> list[FieldCandidate]:
    """Pembungkus lama: teks polos → field item pertama."""
    res = extract(layout_from_text(ext.text), type_code, [(c, c) for c in product_codes or []])
    if not res.items:
        return []
    return [FieldCandidate(f.key, f.value, f.unit, f.confidence, f.snippet, f.page) for f in res.items[0].values()]


def field_label(type_code: str, key: str) -> str:
    dt = DOC_TYPE_BY_CODE.get(type_code)
    spec = dt.field(key) if dt else None
    return spec.label if spec else key


__all__ = ["parse_number", "extract", "classify", "classify_ranked", "classify_layout", "document_meta",
           "ExtractionResult", "FieldResult", "DOC_TYPES"]
