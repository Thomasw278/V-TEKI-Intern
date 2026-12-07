"""Model tata letak dokumen: kata + koordinat, baris, segmen (kolom), halaman.

Semua format (PDF teks, PDF hasil scan, foto/scan, XLSX, CSV, DOCX, TXT) diubah ke
struktur yang sama sehingga mesin ekstraksi bisa mencari informasi di posisi mana
pun: di kanan label, di bawah label, di tabel, di atas, atau di bagian bawah halaman.

Sistem koordinat per jenis halaman:
- "pdf" / "image": titik atau piksel, origin kiri-atas (x ke kanan, y ke bawah)
- "text": x = posisi karakter, y = nomor baris
- "sheet": x = indeks kolom, y = indeks baris (XLSX, CSV, DOCX)
"""
from __future__ import annotations

import csv
import io
import re
import statistics
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from xml.etree import ElementTree as ET


@dataclass
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    conf: float = 1.0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def h(self) -> float:
        return max(self.y1 - self.y0, 1e-6)


@dataclass
class Segment:
    """Sekelompok kata yang berdekatan di satu baris (≈ satu sel/kolom)."""
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Line:
    page: int
    index: int
    segments: list[Segment]

    @property
    def words(self) -> list[Word]:
        return [w for s in self.segments for w in s.words]

    @property
    def text(self) -> str:
        return "  ".join(s.text for s in self.segments)

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

    @property
    def y0(self) -> float:
        return min(w.y0 for w in self.words)

    @property
    def y1(self) -> float:
        return max(w.y1 for w in self.words)


@dataclass
class Page:
    number: int
    kind: str  # pdf | image | text | sheet
    width: float
    height: float
    lines: list[Line] = field(default_factory=list)
    name: str = ""
    ocr: bool = False
    preview_lines: list[str] | None = None          # untuk "text"
    preview_rows: list[list[str]] | None = None     # untuk "sheet"
    rules: list[tuple[float, float, float]] = field(default_factory=list)  # garis vertikal (x, y0, y1): batas kolom tabel


@dataclass
class DocLayout:
    pages: list[Page]
    method: str
    warnings: list[str] = field(default_factory=list)

    @property
    def lines(self) -> list[Line]:
        return [ln for p in self.pages for ln in p.lines]

    @property
    def text(self) -> str:
        return "\n\f\n".join("\n".join(ln.text for ln in p.lines) for p in self.pages)

    def page(self, n: int) -> Page:
        return self.pages[n]

    def bbox(self, page_no: int, words: list[Word]) -> dict | None:
        """Kotak sumber yang dinormalisasi untuk ditampilkan di pratinjau."""
        if not words:
            return None
        p = self.pages[page_no]
        x0, y0 = min(w.x0 for w in words), min(w.y0 for w in words)
        x1, y1 = max(w.x1 for w in words), max(w.y1 for w in words)
        if p.kind in ("text", "sheet"):
            return {"page": page_no, "r0": int(y0), "r1": int(y1) - 1 if y1 > y0 + 0.5 else int(y0),
                    "c0": int(x0), "c1": max(int(x1) - 1, int(x0))}
        pad = 2.0
        return {
            "page": page_no,
            "x0": round(max(0.0, (x0 - pad) / p.width), 4),
            "y0": round(max(0.0, (y0 - pad) / p.height), 4),
            "x1": round(min(1.0, (x1 + pad) / p.width), 4),
            "y1": round(min(1.0, (y1 + pad) / p.height), 4),
        }

    def preview(self) -> dict:
        """Struktur ringan untuk pratinjau di frontend (disimpan di database)."""
        out = []
        for p in self.pages:
            d: dict = {"n": p.number, "kind": p.kind, "w": round(p.width, 1), "h": round(p.height, 1), "ocr": p.ocr}
            if p.name:
                d["name"] = p.name
            if p.kind == "text":
                d["lines"] = (p.preview_lines or [])[:600]
            elif p.kind == "sheet":
                d["rows"] = [r[:40] for r in (p.preview_rows or [])[:400]]
            out.append(d)
        return {"method": self.method, "pages": out}


# ---------------------------------------------------------------- utilitas baris
def group_lines(words: list[Word], page_no: int, gap_factor: float = 1.6,
                rules: list[tuple[float, float, float]] | None = None) -> list[Line]:
    """Kelompokkan kata menjadi baris visual, lalu pecah baris menjadi segmen (kolom).

    `rules` = garis vertikal (x, y_atas, y_bawah), mis. garis sel tabel: kata di kiri dan kanan garis
    selalu masuk segmen berbeda walaupun jaraknya rapat (angka rata kanan + teks rata kiri).
    """
    words = [w for w in words if w.text.strip()]
    if not words:
        return []
    words.sort(key=lambda w: (w.cy, w.x0))
    med_h = statistics.median(w.h for w in words)
    rows: list[list[Word]] = []
    centers: list[float] = []
    for w in words:
        placed = False
        # bandingkan dengan beberapa baris terakhir (dokumen miring sedikit tetap tertangkap)
        for i in range(len(rows) - 1, max(-1, len(rows) - 4), -1):
            if abs(centers[i] - w.cy) <= med_h * 0.55:
                rows[i].append(w)
                centers[i] = statistics.fmean(x.cy for x in rows[i])
                placed = True
                break
        if not placed:
            rows.append([w])
            centers.append(w.cy)
    order = sorted(range(len(rows)), key=lambda i: centers[i])
    lines = []
    for idx, i in enumerate(order):
        ws = sorted(rows[i], key=lambda w: w.x0)
        cy = centers[i]
        row_rules = [x for x, a, b in rules or () if a - 1 <= cy <= b + 1]
        lines.append(Line(page_no, idx, split_segments(ws, gap_factor, row_rules)))
    return lines


def split_segments(ws: list[Word], gap_factor: float = 1.6, rules: list[float] | None = None) -> list[Segment]:
    if not ws:
        return []
    char_w = statistics.median(max((w.x1 - w.x0) / max(len(w.text), 1), 0.5) for w in ws)
    space = char_w * 1.0
    segs: list[list[Word]] = [[ws[0]]]
    for prev, w in zip(ws, ws[1:]):
        gap = w.x0 - prev.x1
        ruled = any(prev.x1 - 0.5 <= x <= w.x0 + 0.5 for x in rules or ())
        if ruled or gap > max(space * gap_factor * 2.2, char_w * 3.2):
            segs.append([w])
        else:
            segs[-1].append(w)
    return [Segment(s) for s in segs]


# ---------------------------------------------------------------- TXT / MD
_SEG_SPLIT = re.compile(r"\t+|\s{2,}|\s*\|\s*")


def text_page(text: str, page_no: int = 0) -> Page:
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines: list[Line] = []
    for y, raw in enumerate(raw_lines):
        raw = raw.expandtabs(4)
        if not raw.strip():
            continue
        segs = []
        pos = 0
        for part in _SEG_SPLIT.split(raw):
            if not part:
                continue
            start = raw.find(part, pos)
            pos = start + len(part)
            words = []
            for m in re.finditer(r"\S+", part):
                words.append(Word(m.group(0), start + m.start(), y, start + m.end(), y + 1))
            if words:
                segs.append(Segment(words))
        if segs:
            lines.append(Line(page_no, len(lines), segs))
    width = max((len(r) for r in raw_lines), default=1)
    return Page(page_no, "text", float(width), float(len(raw_lines)), lines, preview_lines=raw_lines)


# ---------------------------------------------------------------- grid (XLSX, CSV, DOCX)
def _cell_text(v, number_format: str = "") -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "ya" if v else "tidak"
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        if "%" in (number_format or ""):
            return f"{v * 100:g}%"
        if v.is_integer():
            return str(int(v))
        t = f"{v:.6f}".rstrip("0").rstrip(".")
        # tepat 3 desimal ("10.339") ambigu dengan pemisah ribuan → tambah 0 agar terbaca 10,339
        return t + "0" if re.fullmatch(r"-?\d+\.\d{3}", t) else t
    if isinstance(v, int):
        if "%" in (number_format or ""):
            return f"{v * 100}%"
        return str(v)
    return str(v).strip()


def grid_page(rows: list[list[str]], page_no: int, name: str = "") -> Page:
    lines: list[Line] = []
    for y, row in enumerate(rows):
        segs = []
        for x, val in enumerate(row):
            val = (val or "").strip()
            if not val:
                continue
            words = [Word(t, x + i / max(len(val.split()), 1) * 0.9, y, x + (i + 1) / max(len(val.split()), 1) * 0.9, y + 1)
                     for i, t in enumerate(val.split())]
            # seluruh sel = satu segmen; posisi kolom = indeks sel
            for w in words:
                w.x0, w.x1 = float(x), float(x + 1)
            segs.append(Segment(words))
        if segs:
            lines.append(Line(page_no, len(lines), segs))
    width = max((len(r) for r in rows), default=1)
    return Page(page_no, "sheet", float(width), float(len(rows)), lines, name=name, preview_rows=rows)


_REF = re.compile(r"(?:'?([^'!]+)'?!)?\$?([A-Z]{1,3})\$?(\d+)")
_RANGE = re.compile(r"(?:'?([^'!]+)'?!)?\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)")
_FUNCS = {"SUM": sum, "AVERAGE": lambda v: sum(v) / len(v) if v else 0, "MIN": lambda v: min(v, default=0),
          "MAX": lambda v: max(v, default=0), "COUNT": len}


def _col_idx(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


class _FormulaEval:
    """Menghitung rumus sederhana (SUM/AVERAGE/MIN/MAX, + − × ÷, referensi sel) yang hasilnya tidak tersimpan.

    Berkas Excel buatan sistem lain (ERP, skrip) sering menyimpan rumus tanpa nilai hasil; openpyxl lalu
    membaca sel itu kosong. Rumus yang lebih rumit dibiarkan kosong (tidak ditebak).
    """

    def __init__(self, wb_formula, wb_values):
        self.f, self.v = wb_formula, wb_values
        self.memo: dict[tuple[str, int, int], float | None] = {}

    def value(self, sheet: str, row: int, col: int, depth: int = 0) -> float | None:
        key = (sheet, row, col)
        if key in self.memo:
            return self.memo[key]
        self.memo[key] = None  # pengaman referensi melingkar
        out = None
        try:
            raw = self.v[sheet].cell(row, col).value
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                out = float(raw)
            else:
                fx = self.f[sheet].cell(row, col).value
                if isinstance(fx, str) and fx.startswith("=") and depth < 40:
                    out = self.formula(sheet, fx[1:], depth + 1)
                elif isinstance(fx, (int, float)) and not isinstance(fx, bool):
                    out = float(fx)
        except (KeyError, ValueError, IndexError):
            out = None
        self.memo[key] = out
        return out

    def _range(self, sheet: str, m: re.Match, depth: int) -> list[float]:
        sh = m.group(1) or sheet
        c0, r0, c1, r1 = _col_idx(m.group(2)), int(m.group(3)), _col_idx(m.group(4)), int(m.group(5))
        vals = []
        for r in range(min(r0, r1), min(max(r0, r1), min(r0, r1) + 5000) + 1):
            for c in range(min(c0, c1), max(c0, c1) + 1):
                v = self.value(sh, r, c, depth)
                if v is not None:
                    vals.append(v)
        return vals

    def formula(self, sheet: str, expr: str, depth: int) -> float | None:
        expr = expr.strip().upper().replace(";", ",")

        def func(m: re.Match) -> str:
            vals: list[float] = []
            for arg in m.group(2).split(","):
                arg = arg.strip()
                rm = _RANGE.fullmatch(arg)
                if rm:
                    vals += self._range(sheet, rm, depth)
                    continue
                v = self._expr(sheet, arg, depth)
                if v is None:
                    raise ValueError(arg)
                vals.append(v)
            return repr(float(_FUNCS[m.group(1)](vals)))

        try:
            prev = None
            while prev != expr:  # fungsi terdalam lebih dulu
                prev = expr
                expr = re.sub(r"\b(SUM|AVERAGE|MIN|MAX|COUNT)\(([^()]*)\)", func, expr)
            return self._expr(sheet, expr, depth)
        except (ValueError, ZeroDivisionError, KeyError):
            return None

    def _expr(self, sheet: str, expr: str, depth: int) -> float | None:
        def ref(m: re.Match) -> str:
            v = self.value(m.group(1) or sheet, int(m.group(3)), _col_idx(m.group(2)), depth)
            if v is None:
                raise ValueError(m.group(0))
            return f"({v!r})"

        body = _REF.sub(ref, expr)
        if not re.fullmatch(r"[\d.eE+\-*/() ]+", body):
            return None  # rumus yang tidak dikenal (IF, VLOOKUP, teks) tidak ditebak
        return float(eval(body, {"__builtins__": {}}, {}))  # noqa: S307 — hanya angka & operator (dicek di atas)


def xlsx_layout(path: Path) -> DocLayout:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), data_only=True)
    wb_f = None
    warnings: list[str] = []
    pages = []
    for i, ws in enumerate(wb.worksheets):
        if getattr(ws, "sheet_state", "visible") != "visible":
            continue  # lembar tersembunyi biasanya tabel bantu/rumus, bukan isi dokumen
        rows: list[list[str]] = []
        for r_idx, row in enumerate(ws.iter_rows()):
            if r_idx >= 3000:
                break
            cells = []
            for c in row[:60]:
                v = c.value
                if v is None:
                    if wb_f is None:
                        wb_f = load_workbook(str(path), data_only=False)
                        ev = _FormulaEval(wb_f, wb)
                    fx = wb_f[ws.title].cell(c.row, c.column).value
                    if isinstance(fx, str) and fx.startswith("="):
                        v = ev.value(ws.title, c.row, c.column)
                        if v is None:
                            warnings.append(f"Rumus {ws.title}!{c.coordinate} tidak bisa dihitung ulang; buka & simpan ulang di Excel.")
                cells.append(_cell_text(v, getattr(c, "number_format", "") or ""))
            rows.append(cells)
        while rows and not any(rows[-1]):
            rows.pop()
        if any(any(c for c in r) for r in rows):
            pages.append(grid_page(rows, len(pages), ws.title))
    return DocLayout(pages, "xlsx", warnings[:3])


def xls_layout(path: Path) -> DocLayout:
    """Excel lama (.xls, format BIFF) — masih umum dari aplikasi akuntansi/ERP lama."""
    import xlrd

    book = xlrd.open_workbook(str(path), formatting_info=False)
    pages = []
    for sh in book.sheets():
        if getattr(sh, "visibility", 0):
            continue
        rows: list[list[str]] = []
        for r in range(min(sh.nrows, 3000)):
            out = []
            for c in range(min(sh.ncols, 60)):
                cell = sh.cell(r, c)
                v = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        v = xlrd.xldate.xldate_as_datetime(v, book.datemode)
                    except (ValueError, OverflowError):
                        pass
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    v = bool(v)
                elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
                    v = None
                out.append(_cell_text(v))
            rows.append(out)
        while rows and not any(rows[-1]):
            rows.pop()
        if any(any(c for c in r) for r in rows):
            pages.append(grid_page(rows, len(pages), sh.name))
    return DocLayout(pages, "xls")


def csv_layout(path: Path) -> DocLayout:
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    text = text or ""
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = ";" if text.count(";") > text.count(",") else ","
    rows = [list(r) for r in csv.reader(io.StringIO(text), delimiter=delim)][:3000]
    return DocLayout([grid_page(rows, 0, "CSV")], "csv")


W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def docx_layout(path: Path) -> DocLayout:
    """DOCX: paragraf → baris 1 sel, tabel → baris multi-sel (urutan dokumen dipertahankan)."""
    with zipfile.ZipFile(str(path)) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    body = root.find(f"{W_NS}body")
    rows: list[list[str]] = []

    def para_text(p) -> str:
        return " ".join(c for c in para_cells(p)).strip()

    def para_cells(p) -> list[str]:
        """Teks paragraf dipecah di TAB: "Volume<TAB>: 1.250 L" = label dan nilai di kolom berbeda."""
        cells, cur = [], []
        for node in p.iter():
            if node.tag == f"{W_NS}t":
                cur.append(node.text or "")
            elif node.tag == f"{W_NS}tab":
                cells.append("".join(cur))
                cur = []
            elif node.tag in (f"{W_NS}br", f"{W_NS}cr"):
                cur.append(" ")
        cells.append("".join(cur))
        return [re.sub(r"\s+", " ", c).strip() for c in cells if c.strip()]

    for el in list(body) if body is not None else []:
        if el.tag == f"{W_NS}p":
            cells = para_cells(el)
            if cells:
                # "Volume" | ": 1.250 L" → nilai tanpa tanda titik dua di depan
                rows.append([re.sub(r"^[:=]\s*", "", c) for c in cells])
        elif el.tag == f"{W_NS}tbl":
            for tr in el.iter(f"{W_NS}tr"):
                cells = [" ".join(para_text(p) for p in tc.iter(f"{W_NS}p")).strip() for tc in tr.findall(f"{W_NS}tc")]
                if any(cells):
                    rows.append(cells)
            rows.append([])
    return DocLayout([grid_page(rows, 0, "Dokumen")], "docx")


# ---------------------------------------------------------------- PDF
def _lightness(color) -> float:
    """Kecerahan warna isi karakter PDF (0 hitam … 1 putih); tidak dikenal → 0."""
    try:
        vals = [float(v) for v in (color if isinstance(color, (list, tuple)) else [color])]
    except (TypeError, ValueError):
        return 0.0
    if len(vals) == 1:
        return vals[0]
    if len(vals) == 3:
        return sum(vals) / 3
    if len(vals) == 4:  # CMYK
        c, m, y, k = vals
        return (1 - k) * (1 - (c + m + y) / 3)
    return 0.0


def _char_angle(obj: dict) -> float:
    """Sudut putar karakter (derajat) dari matriks teks PDF."""
    import math

    m = obj.get("matrix") or (1, 0, 0, 1, 0, 0)
    a, b = float(m[0]), float(m[1])
    return abs(math.degrees(math.atan2(b, a))) % 180


def watermark_filter(chars: list[dict]) -> tuple[set[int], str]:
    """Kenali karakter watermark/stempel: teks diagonal/tegak, atau huruf raksasa berwarna pucat.

    Mengembalikan id objek yang harus diabaikan + teks watermark (untuk catatan).
    Bila sebagian besar teks halaman memang diputar (halaman landscape), tidak ada yang dibuang.
    """
    if not chars:
        return set(), ""
    sizes = sorted(float(c.get("size") or 0) for c in chars)
    body = sizes[len(sizes) // 2] or 10.0
    flagged: list[dict] = []
    rotated = 0
    for c in chars:
        ang = _char_angle(c)
        is_rot = min(ang, 180 - ang) > 4 or not c.get("upright", True)
        size = float(c.get("size") or 0)
        huge = size > body * 3.2 and (_lightness(c.get("non_stroking_color")) > 0.72 or size > body * 5)
        if is_rot:
            rotated += 1
        if is_rot or huge:
            flagged.append(c)
    if rotated > len(chars) * 0.3:
        flagged = [c for c in flagged if float(c.get("size") or 0) > body * 3.2]
    text = "".join(c.get("text", "") for c in sorted(flagged, key=lambda c: (c.get("x0", 0))))
    return {id(c) for c in flagged}, re.sub(r"\s+", "", text)[:40]


def _pdf_rules(pg) -> list[tuple[float, float, float]]:
    """Garis vertikal halaman (garis sel tabel, tepi kotak) sebagai (x, y_atas, y_bawah)."""
    out = []
    try:
        for e in pg.edges:
            if e.get("orientation") == "v" and float(e["bottom"]) - float(e["top"]) >= 6:
                out.append((float(e["x0"]), float(e["top"]), float(e["bottom"])))
    except Exception:  # PDF dengan objek gambar tidak standar
        return []
    return out


def _join_scripts(ws: list[Word]) -> list[Word]:
    """Superskrip/subskrip PDF ditulis dengan huruf kecil di ketinggian lain, jadi terbaca sebagai kata terpisah:
    "m" "3" (m³), "CO" "2" "e" (CO₂e), "N" "2" "O". Angka kecil yang menempel pada kata sebelumnya digabung
    kembali (beserta kata yang menempel sesudahnya, mis. "/bulan"), supaya "22.109 m 3" tidak menghasilkan angka "3"."""
    if len(ws) < 2:
        return ws
    ws = list(ws)
    alive = [True] * len(ws)
    for i, w in enumerate(ws):
        if not re.fullmatch(r"[0-9]{1,2}[)\]]?", w.text):
            continue
        hw = w.y1 - w.y0
        host = None
        for j, a in enumerate(ws):
            if j == i or not alive[j] or not re.search(r"[A-Za-z]$", a.text):
                continue
            ha = a.y1 - a.y0
            if hw < 0.85 * ha and -0.6 <= w.x0 - a.x1 <= 1.5 and min(a.y1, w.y1) - max(a.y0, w.y0) > -0.3 * ha:
                host = j
                break
        if host is None:
            continue
        a = ws[host]
        text, x1 = a.text + w.text, max(a.x1, w.x1)
        alive[i] = False
        # kata yang menempel tepat sesudah skrip: "O" (N₂O), "e" (CO₂e), "/bulan", ")"
        for k, c in enumerate(ws):
            if alive[k] and k != host and -0.6 <= c.x0 - w.x1 <= 1.2 and min(a.y1, c.y1) - max(a.y0, c.y0) > 0.5 * (a.y1 - a.y0):
                text, x1 = text + c.text, max(x1, c.x1)
                alive[k] = False
                break
        ws[host] = Word(text, a.x0, a.y0, x1, a.y1, a.conf)
    return [w for w, ok in zip(ws, alive) if ok]


def pdf_layout(path: Path, ocr_cache_dir: Path | None = None) -> DocLayout:
    """PDF teks dibaca langsung; halaman tanpa teks (hasil scan) di-OCR per halaman.

    Watermark diagonal (mis. "SINTETIS", "COPY", "DRAFT") dan stempel huruf besar dibuang
    sebelum kata disusun, supaya hurufnya tidak menyusup ke baris tabel.
    """
    import pdfplumber

    from . import ocr

    pages: list[Page] = []
    warnings: list[str] = []
    used_ocr = False
    marks: set[str] = set()
    with pdfplumber.open(str(path)) as pdf:
        for i, pg in enumerate(pdf.pages[:200]):
            drop, mark = watermark_filter(pg.chars)
            if drop:
                pg = pg.filter(lambda o, _d=drop: id(o) not in _d)
                if mark:
                    marks.add(mark)
            words = pg.extract_words(x_tolerance=1.5, y_tolerance=2.5, keep_blank_chars=False, use_text_flow=False)
            text_chars = sum(len(w["text"]) for w in words)
            if text_chars >= 25:
                ws = _join_scripts([Word(w["text"], float(w["x0"]), float(w["top"]), float(w["x1"]), float(w["bottom"]))
                                    for w in words])
                rules = _pdf_rules(pg)
                pages.append(Page(i, "pdf", float(pg.width), float(pg.height), group_lines(ws, i, rules=rules), rules=rules))
                continue
            # halaman hasil scan → OCR
            img = pdf.pages[i].to_image(resolution=300).original
            res = ocr.ocr_image(img)
            used_ocr = True
            if res is None:
                warnings.append(f"Halaman {i + 1} berupa gambar tetapi OCR (Tesseract) belum terpasang.")
                pages.append(Page(i, "pdf", float(pg.width), float(pg.height), []))
                continue
            if ocr_cache_dir:
                res.image.save(ocr_cache_dir / f"p{i}.png", optimize=True)
            pages.append(Page(i, "image", float(res.width), float(res.height), group_lines(res.words, i, rules=res.rules), ocr=True,
                              rules=res.rules))
            warnings.extend(f"Halaman {i + 1}: {w}" for w in res.notes)
    if marks:
        warnings.append(f"Watermark diabaikan: {', '.join(sorted(marks))}")
    return DocLayout(pages, "pdf+ocr" if used_ocr else "pdf", warnings)


def image_layout(path: Path, ocr_cache_dir: Path | None = None) -> DocLayout:
    from PIL import Image

    from . import ocr

    pages: list[Page] = []
    warnings: list[str] = []
    with Image.open(str(path)) as im:
        n = getattr(im, "n_frames", 1)
        for i in range(min(n, 50)):
            im.seek(i)
            frame = im.copy()
            res = ocr.ocr_image(frame)
            if res is None:
                return DocLayout([Page(0, "image", float(frame.width), float(frame.height), [])], "none",
                                 ["OCR (Tesseract) belum terpasang — isi field secara manual."])
            if ocr_cache_dir:
                res.image.save(ocr_cache_dir / f"p{i}.png", optimize=True)
            pages.append(Page(i, "image", float(res.width), float(res.height), group_lines(res.words, i, rules=res.rules), ocr=True,
                              rules=res.rules))
            warnings.extend(res.notes)
    return DocLayout(pages, "ocr", warnings)


IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".heic", ".heif"}


def _register_heif() -> None:
    """Foto iPhone (HEIC/HEIF). Tanpa pustaka pillow-heif berkas ini ditolak dengan pesan jelas."""
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass


def build_layout(path: str | Path, ocr_cache_dir: str | Path | None = None) -> DocLayout:
    p = Path(path)
    ext = p.suffix.lower()
    cache = Path(ocr_cache_dir) if ocr_cache_dir else None
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
    try:
        if ext == ".pdf":
            return pdf_layout(p, cache)
        if ext in (".xlsx", ".xlsm"):
            return xlsx_layout(p)
        if ext == ".xls":
            return xls_layout(p)
        if ext == ".csv":
            return csv_layout(p)
        if ext == ".docx":
            return docx_layout(p)
        if ext in IMAGE_EXT:
            if ext in (".heic", ".heif"):
                _register_heif()
            return image_layout(p, cache)
        if ext in (".txt", ".md", ".text"):
            raw = p.read_bytes()
            for enc in ("utf-8-sig", "cp1252", "latin-1"):
                try:
                    return DocLayout([text_page(raw.decode(enc))], "txt")
                except UnicodeDecodeError:
                    continue
    except Exception as exc:  # berkas rusak / terenkripsi
        return DocLayout([], "error", [f"Berkas tidak bisa dibaca: {exc}"])
    return DocLayout([], "none", [f"Format {ext} belum didukung"])


def layout_from_text(text: str) -> DocLayout:
    return DocLayout([text_page(text)], "txt")
