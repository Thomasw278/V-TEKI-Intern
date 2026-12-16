"""Render `DocSpec` ke berbagai format berkas untuk pengujian pembaca dokumen."""
from __future__ import annotations

import csv
import os
import random
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .corpus import DocSpec


def _font(*candidates: str) -> str:
    """Font pertama yang ada di mesin ini (Linux, Windows, macOS); bisa dipaksa lewat BENCH_FONT_DIR."""
    roots = [Path(d) for d in (os.environ.get("BENCH_FONT_DIR"), "/usr/share/fonts/truetype/dejavu",
                               os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                               "/System/Library/Fonts/Supplemental", "/Library/Fonts") if d]
    for name in candidates:
        for root in roots:
            if (root / name).exists():
                return str(root / name)
    return str(Path("/usr/share/fonts/truetype/dejavu") / candidates[0])


FONT = _font("DejaVuSans.ttf", "arial.ttf", "Arial.ttf")
FONT_B = _font("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf")
NUM_CELL = re.compile(r"^\d{1,3}(?:\.\d{3})*(?:,\d+)?$|^\d+(?:,\d+)?$")


def _cell_number(s: str):
    """Sel tabel yang murni angka (gaya Indonesia) → float, supaya XLSX berisi angka sungguhan."""
    s = s.strip()
    if NUM_CELL.match(s) and not re.fullmatch(r"\d{1,3},\d{3}", s):  # "16,000" gaya Inggris: biarkan teks
        return float(s.replace(".", "").replace(",", "."))
    return None


def grid_rows(spec: DocSpec) -> list[list[str]]:
    rows: list[list[str]] = []
    for b in spec.blocks:
        if b[0] in ("title", "para"):
            rows.append([b[1]])
        elif b[0] == "kv":
            row: list[str] = []
            for i, (k, v) in enumerate(b[1]):
                if i:
                    row.append("")
                row += [k, v]
            rows.append(row)
        elif b[0] == "table":
            rows.append([])
            rows.append(list(b[1]))
            rows += [list(r) for r in b[2]]
            rows.append([])
    return rows


# ---------------------------------------------------------------- PDF (teks)
def to_pdf(spec: DocSpec, path: Path) -> None:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.add_font("dv", "", FONT)
    pdf.add_font("dv", "B", FONT_B)
    pdf.add_page()
    pdf.set_auto_page_break(True, 15)
    W = pdf.w - 2 * pdf.l_margin
    for b in spec.blocks:
        if b[0] == "title":
            pdf.set_font("dv", "B", 12)
            pdf.cell(W, 7, b[1], align="C", new_x="LMARGIN", new_y="NEXT")
        elif b[0] == "para":
            pdf.set_font("dv", "", 9)
            pdf.multi_cell(W, 5, b[1], new_x="LMARGIN", new_y="NEXT")
        elif b[0] == "kv":
            pdf.set_font("dv", "", 9.5)
            half = W / len(b[1])
            for k, v in b[1]:
                pdf.cell(half * 0.42, 6, k)
                pdf.cell(half * 0.58, 6, ": " + v)
            pdf.ln(6)
        elif b[0] == "table":
            head, rows = b[1], b[2]
            lens = [max(len(str(x)) for x in [h] + [r[i] for r in rows]) + 2 for i, h in enumerate(head)]
            ws = [W * n / sum(lens) for n in lens]
            pdf.ln(2)
            pdf.set_font("dv", "B", 8.5)
            for w, h in zip(ws, head):
                pdf.cell(w, 7, h, border=1, align="C")
            pdf.ln(7)
            pdf.set_font("dv", "", 8.5)
            for r in rows:
                for i, (w, c) in enumerate(zip(ws, r)):
                    pdf.cell(w, 6, c, border=1, align="R" if _cell_number(c) is not None else "L")
                pdf.ln(6)
            pdf.ln(2)
    pdf.output(str(path))


# ---------------------------------------------------------------- gambar (scan / foto)
def render_image(spec: DocSpec, width: int = 1240) -> Image.Image:
    """Halaman A4 ±150 dpi, tata letak mirip PDF."""
    H = int(width * 1.414)
    img = Image.new("L", (width, H), 255)
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, 22)
    fb = ImageFont.truetype(FONT_B, 26)
    fs = ImageFont.truetype(FONT, 20)
    m = 90
    W = width - 2 * m
    y = 80
    for b in spec.blocks:
        if b[0] == "title":
            tw = d.textlength(b[1], font=fb)
            d.text(((width - tw) / 2, y), b[1], font=fb, fill=0)
            y += 44
        elif b[0] == "para":
            words, line = b[1].split(), ""
            for w in words:
                if d.textlength(line + " " + w, font=fs) > W:
                    d.text((m, y), line.strip(), font=fs, fill=0)
                    y += 32
                    line = ""
                line += " " + w
            d.text((m, y), line.strip(), font=fs, fill=0)
            y += 40
        elif b[0] == "kv":
            half = W / len(b[1])
            for i, (k, v) in enumerate(b[1]):
                x = m + i * half
                d.text((x, y), k, font=f, fill=0)
                d.text((x + half * 0.42, y), ": " + v, font=f, fill=0)
            y += 38
        elif b[0] == "table":
            head, rows = b[1], b[2]
            lens = [max(len(str(x)) for x in [h] + [r[i] for r in rows]) + 2 for i, h in enumerate(head)]
            ws = [W * n / sum(lens) for n in lens]
            y += 10
            for ri, r in enumerate([head] + rows):
                x = m
                font = ImageFont.truetype(FONT_B, 19) if ri == 0 else ImageFont.truetype(FONT, 19)
                for w, c in zip(ws, r):
                    d.rectangle([x, y, x + w, y + 40], outline=0, width=2)
                    tw = d.textlength(c, font=font)
                    tx = x + w - tw - 8 if ri and _cell_number(c) is not None else x + 8
                    d.text((tx, y + 9), c, font=font, fill=0)
                    x += w
                y += 40
            y += 24
    return img.crop((0, 0, width, max(y + 80, int(H * 0.5))))


def photo(img: Image.Image, rng: random.Random, strength: float = 1.0) -> Image.Image:
    """Distorsi foto HP: miring, bayangan, buram, noise, sedikit kontras rendah."""
    import numpy as np

    img = img.convert("L")
    pad = Image.new("L", (img.width + 160, img.height + 160), 235)
    pad.paste(img, (80, 80))
    img = pad.rotate(rng.uniform(-2.5, 2.5) * strength, resample=Image.BICUBIC, fillcolor=120, expand=False)
    a = np.asarray(img).astype(np.float32)
    h, w = a.shape
    gx = np.linspace(1.0, 1.0 - 0.28 * strength * rng.uniform(0.5, 1), w)[None, :]
    gy = np.linspace(1.0 - 0.18 * strength * rng.uniform(0, 1), 1.0, h)[:, None]
    a = a * gx * gy                                 # bayangan / pencahayaan tidak rata
    a = 40 + a * 0.8                                # kontras turun (kertas tidak putih bersih)
    a += np.random.default_rng(rng.randint(0, 10 ** 6)).normal(0, 7 * strength, a.shape)
    img = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
    img = img.filter(ImageFilter.GaussianBlur(0.5 + 0.5 * strength * rng.random()))
    return img.convert("RGB")


def scan(img: Image.Image, rng: random.Random) -> Image.Image:
    return img.rotate(rng.uniform(-0.8, 0.8), resample=Image.BICUBIC, fillcolor=255, expand=True)


def to_image(spec: DocSpec, path: Path, rng: random.Random, kind: str) -> None:
    img = render_image(spec)
    if kind == "scan":
        scan(img, rng).save(path)
        return
    img = photo(img, rng)
    if kind == "photo_exif":
        # kamera HP menyimpan piksel tegak lurus lalu memberi tag orientasi EXIF 6 (putar 90°)
        img = img.transpose(Image.ROTATE_90)
        exif = Image.Exif()
        exif[0x0112] = 6
        img.save(path, quality=72, exif=exif)
        return
    if path.suffix.lower() == ".heic":
        import pillow_heif

        pillow_heif.register_heif_opener()
        img.save(path, quality=70)
        return
    img.save(path, quality=62)


# ---------------------------------------------------------------- spreadsheet & teks
def to_xlsx(spec: DocSpec, path: Path, formulas: bool = True) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    r = 0
    for b in spec.blocks:
        if b[0] == "table":
            r += 1
            ws.append([])
            head, rows = b[1], b[2]
            ws.append(list(head))
            r += 1
            first = r + 1
            for row in rows:
                ws.append([_cell_number(c) if _cell_number(c) is not None else c for c in row])
                r += 1
            if formulas and len(rows) > 1:
                # baris total memakai rumus SUM: openpyxl tidak menyimpan hasilnya (seperti berkas buatan sistem lain)
                tot = ["Total"] + [None] * (len(head) - 1)
                for ci in range(1, len(head)):
                    if all(_cell_number(row[ci]) is not None for row in rows) and not re.search(r"%|tahun|dosis|jarak|rit\b", head[ci], re.I):
                        col = chr(ord("A") + ci)
                        tot[ci] = f"=SUM({col}{first}:{col}{r})"
                ws.append(tot)
                r += 1
            ws.append([])
            r += 1
        else:
            for row in grid_rows(DocSpec(spec.type, spec.template, [b])):
                ws.append(row)
                r += 1
    wb.save(str(path))


def to_xls(spec: DocSpec, path: Path) -> None:
    import xlwt

    wb = xlwt.Workbook()
    ws = wb.add_sheet("Sheet1")
    for ri, row in enumerate(grid_rows(spec)):
        for ci, c in enumerate(row):
            n = _cell_number(c)
            ws.write(ri, ci, n if n is not None else c)
    wb.save(str(path))


def to_csv(spec: DocSpec, path: Path, rng: random.Random) -> None:
    delim = rng.choice([";", ","])
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=delim)
        for row in grid_rows(spec):
            w.writerow(row)


def to_docx(spec: DocSpec, path: Path) -> None:
    def p(text: str) -> str:
        return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'

    body = []
    for b in spec.blocks:
        if b[0] in ("title", "para"):
            body.append(p(b[1]))
        elif b[0] == "kv":
            # label dan nilai dipisah TAB (pola umum surat Word)
            runs = []
            for i, (k, v) in enumerate(b[1]):
                if i:
                    runs.append("<w:r><w:tab/><w:tab/></w:r>")
                runs.append(f'<w:r><w:t xml:space="preserve">{escape(k)}</w:t></w:r><w:r><w:tab/></w:r>'
                            f'<w:r><w:t xml:space="preserve">: {escape(v)}</w:t></w:r>')
            body.append("<w:p>" + "".join(runs) + "</w:p>")
        elif b[0] == "table":
            trs = []
            for row in [b[1]] + b[2]:
                tcs = "".join(f"<w:tc>{p(c)}</w:tc>" for c in row)
                trs.append(f"<w:tr>{tcs}</w:tr>")
            body.append("<w:tbl>" + "".join(trs) + "</w:tbl>")
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
           + "".join(body) + "</w:body></w:document>")
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          "</Types>")
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>')
    with zipfile.ZipFile(str(path), "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)


def to_txt(spec: DocSpec, path: Path) -> None:
    """Ekspor teks lebar-tetap (seperti laporan dari sistem lama): kolom tabel rata dengan spasi."""
    out = []
    for blk in spec.blocks:
        if blk[0] == "table":
            rows = [blk[1]] + blk[2]
            ws = [max(len(r[i]) for r in rows) + 3 for i in range(len(blk[1]))]
            out.append("")
            for r in rows:
                out.append("".join(c.rjust(w - 3) + "   " if _cell_number(c) is not None else c.ljust(w) for c, w in zip(r, ws)).rstrip())
            out.append("")
        else:
            for row in grid_rows(DocSpec(spec.type, spec.template, [blk])):
                out.append("   ".join(c for c in row if c))
    path.write_text("\n".join(out), encoding="utf-8")


FORMATS = {
    "pdf": ".pdf", "scan": ".png", "photo": ".jpg", "photo_exif": ".jpg", "heic": ".heic",
    "xlsx": ".xlsx", "xls": ".xls", "csv": ".csv", "docx": ".docx", "txt": ".txt",
}


def render(spec: DocSpec, fmt: str, path: Path, rng: random.Random) -> None:
    if fmt == "pdf":
        to_pdf(spec, path)
    elif fmt in ("scan", "photo", "photo_exif", "heic"):
        to_image(spec, path, rng, fmt)
    elif fmt == "xlsx":
        to_xlsx(spec, path)
    elif fmt == "xls":
        to_xls(spec, path)
    elif fmt == "csv":
        to_csv(spec, path, rng)
    elif fmt == "docx":
        to_docx(spec, path)
    elif fmt == "txt":
        to_txt(spec, path)
    else:
        raise ValueError(fmt)
