"""Pemrosesan dokumen: tata letak → klasifikasi → ekstraksi multi-strategi → status perlu tinjauan."""
from __future__ import annotations

import logging
import re
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.catalog import DOC_TYPE_BY_CODE
from ..core.extraction import ExtractionResult, classify_ranked, content_scores, extract, layout_title, parse_number
from ..core.layout import DocLayout, build_layout
from ..database import SessionLocal
from ..models import Document, DocumentType, ExtractedField, Product, ReportingPeriod, utcnow

log = logging.getLogger(__name__)
MAX_RAW_TEXT = 200_000


def pages_dir(doc: Document) -> Path:
    """Folder cache gambar halaman (hasil OCR yang sudah diluruskan / render PDF)."""
    p = Path(doc.stored_path)
    return p.parent / f"{p.name}.pages"


_CANONICAL = re.compile(r"-?\d+(?:\.\d+)?")


def to_value(type_code: str, key: str, raw: str, style: str | None = None) -> tuple[str, Decimal | None]:
    """Teks → (value_text, value_num) sesuai tipe field.

    `style` ("id"/"en") hanya untuk teks yang diketik pengguna. Tanpa `style`, teks berasal dari ekstraksi atau
    database yang sudah baku (titik = desimal): "2.198" adalah 2,198, bukan 2198.
    """
    dt = DOC_TYPE_BY_CODE.get(type_code)
    spec = dt.field(key) if dt else None
    if spec and spec.kind == "number":
        num = Decimal(raw) if style is None and _CANONICAL.fullmatch(raw) else parse_number(raw, style)
        if num is None:
            raise ValueError(f"'{raw}' bukan angka yang valid untuk {spec.label}")
        return format(num.normalize(), "f"), num
    return raw.strip(), None


def apply_result(doc: Document, res: ExtractionResult) -> None:
    """Ganti field otomatis dengan hasil ekstraksi baru; field yang diisi/dikoreksi manual dipertahankan."""
    manual = {(f.item, f.key) for f in doc.fields if f.source == "manual"}
    for f in list(doc.fields):
        if f.source == "auto":
            doc.fields.remove(f)
    dt = DOC_TYPE_BY_CODE.get(doc.type_code or "")
    for idx, item in enumerate(res.items):
        for key, fr in item.items():
            if (idx, key) in manual:
                continue
            spec = dt.field(key) if dt else None
            try:
                vtext, vnum = to_value(doc.type_code or "", key, fr.value)
            except ValueError:
                continue
            doc.fields.append(ExtractedField(
                item=idx, key=key, label=spec.label if spec else key, value_text=vtext[:255], value_num=vnum,
                unit=fr.unit or (spec.unit if spec else ""), confidence=fr.confidence, snippet=(fr.snippet or "")[:1000],
                page=fr.page, bbox=fr.bbox, alternatives=fr.alternatives or None, method=(fr.method or "")[:60],
                source="auto",
            ))
    doc.doc_number = res.meta.get("doc_number")
    doc.supplier = res.meta.get("supplier")
    doc.doc_date = res.meta.get("doc_date")
    doc.extract_mode = res.mode
    doc.notes = res.notes or None


PHOTO_TIP = ("Ambil ulang dengan cahaya merata tanpa bayangan, kamera sejajar kertas, dan seluruh halaman masuk bingkai. "
             "Untuk scan, pakai minimal 200 dpi.")


def _ocr_conf(layout: DocLayout) -> float | None:
    """Keyakinan OCR rata-rata (None bila dokumen bukan hasil OCR)."""
    ws = [w for p in layout.pages if p.ocr for ln in p.lines for w in ln.words]
    return sum(w.conf for w in ws) / len(ws) if ws else None


# Kategori pilihan saat unggah dipindah otomatis hanya bila isi dokumen jelas menunjukkan kategori lain.
RECLASSIFY_MIN_CONF = 0.8
RECLASSIFY_MAX_RATIO = 0.35   # skor isi kategori pilihan ≤ 35% skor kategori teratas
SUPPORTING_OVERRIDE = 12.0    # isi sekuat ini (tabel BBM, tagihan PLN) tetap kategori bawaan walau judulnya mirip
_SUPPORT_STOP = {"dokumen", "document", "surat", "laporan", "report", "data", "bukti", "pendukung", "perusahaan", "lainnya"}


def _supporting_match(db: Session, layout: DocLayout) -> str | None:
    """Dokumen pendukung buatan superadmin (izin, SOP, sertifikat …): cocok bila semua kata penting nama jenisnya
    muncul di judul/awal dokumen, mis. jenis "Izin Lingkungan" ↔ judul "SURAT KEPUTUSAN IZIN LINGKUNGAN"."""
    head = " ".join(ln.text for p in layout.pages[:1] for ln in p.lines[:6]).lower()
    if not head.strip():
        return None
    best: tuple[int, str] | None = None
    for dt in db.scalars(select(DocumentType).where(DocumentType.builtin.is_not(True), DocumentType.active.is_not(False))):
        words = {w for w in re.findall(r"[a-z0-9]{3,}", f"{dt.name} {dt.name_en or ''}".lower()) if w not in _SUPPORT_STOP}
        name_words = {w for w in re.findall(r"[a-z0-9]{3,}", dt.name.lower()) if w not in _SUPPORT_STOP}
        if name_words and all(re.search(rf"\b{re.escape(w)}", head) for w in name_words):
            n = len(words)
            if best is None or n > best[0]:
                best = (n, dt.code)
    return best[1] if best else None


def _type_name(db: Session, code: str) -> str:
    dt = db.get(DocumentType, code)
    return dt.name if dt else code


def classify_document(db: Session, doc: Document, layout: DocLayout, forced: str | None) -> str | None:
    """Tetapkan kategori dokumen dari ISI-nya. Mengembalikan catatan bila kategori pilihan pengguna dipindah.

    - `forced` (pengguna mengganti kategori secara eksplisit) tidak pernah diubah.
    - Kategori yang dipilih saat unggah (`classify_confidence` masih kosong) dicek terhadap isi dokumen.
    - Tanpa kategori: kategori bawaan dari isi; bila tidak ada, jenis dokumen pendukung yang cocok dengan judul.
    """
    if forced:
        doc.type_code, doc.classify_confidence = forced, 1.0
        return None
    title = layout_title(layout)
    ranked = classify_ranked(layout.text, doc.original_name, title)
    if doc.type_code and doc.classify_confidence is None:
        chosen = doc.type_code
        doc.classify_confidence = 1.0
        if chosen not in DOC_TYPE_BY_CODE or not ranked:
            return None  # dokumen pendukung pilihan pengguna, atau isi tidak menunjukkan apa pun
        top, conf = ranked[0]
        scores = content_scores(layout.text, title)
        if (top != chosen and conf >= RECLASSIFY_MIN_CONF
                and scores.get(chosen, 0.0) <= scores.get(top, 0.0) * RECLASSIFY_MAX_RATIO):
            doc.type_code, doc.classify_confidence = top, conf
            return (f"Isi dokumen menunjukkan kategori \"{_type_name(db, top)}\", bukan \"{_type_name(db, chosen)}\" "
                    "yang dipilih saat unggah, jadi kategorinya dipindahkan otomatis. Ubah kembali bila keliru.")
        return None
    if not doc.type_code:
        # judul yang cocok dengan jenis dokumen pendukung (izin, SOP …) menang atas sinyal isi yang lemah:
        # surat izin boleh saja menyebut "pabrik kelapa sawit" tanpa menjadi dokumen produksi
        sup = _supporting_match(db, layout)
        top_content = max(content_scores(layout.text, title).values(), default=0.0)
        if sup and (not ranked or top_content < SUPPORTING_OVERRIDE):
            doc.type_code, doc.classify_confidence = sup, 0.7
        elif ranked:
            doc.type_code, doc.classify_confidence = ranked[0]
        else:
            doc.type_code, doc.classify_confidence = None, 0.0
    return None


def run_extraction(db: Session, doc: Document, layout: DocLayout, type_code: str | None = None) -> None:
    moved = classify_document(db, doc, layout, type_code)
    if not doc.type_code:
        doc.status = "needs_review"
        doc.error = "Kategori tidak dikenali. Pilih kategori secara manual."
        doc.notes = layout.warnings or None
        return
    if doc.type_code not in DOC_TYPE_BY_CODE:
        # dokumen pendukung buatan superadmin: hanya bukti, tanpa ekstraksi angka & tanpa rumus emisi
        for f in list(doc.fields):
            if f.source == "auto":
                doc.fields.remove(f)
        doc.status, doc.error, doc.extract_mode = "needs_review", None, "kosong"
        doc.notes = ["Dokumen pendukung: tidak ada pembacaan angka otomatis. Periksa isinya lalu ajukan."] + (layout.warnings or [])
        return
    products = [(c, n) for c, n in db.execute(select(Product.code, Product.name).where(Product.company_id == doc.company_id))]
    res = extract(layout, doc.type_code, products)
    apply_result(doc, res)
    if moved:
        doc.notes = [moved] + (doc.notes or [])
    doc.status = "needs_review"
    conf = _ocr_conf(layout)
    blurry = conf is not None and conf < 0.75
    if not layout.text.strip():
        if layout.method == "error":
            doc.error = (layout.warnings or ["Berkas rusak"])[0]
        elif layout.method == "none":
            doc.error = "Teks tidak terbaca. Pasang Tesseract OCR untuk dokumen hasil scan, atau isi field secara manual."
        else:
            doc.error = "Tidak ada teks yang terbaca dari gambar. " + PHOTO_TIP
    elif res.mode == "bukti":
        doc.error = None  # dokumen bukti (master data pemasok, perjanjian pasokan): tanpa angka, memang disengaja
    elif not res.items:
        doc.error = ("Angka tidak terbaca karena gambar kurang jelas. " + PHOTO_TIP if blurry else
                     "Tidak ada field yang terbaca untuk kategori ini. Pastikan kategorinya benar (ubah di atas), "
                     "atau isi field secara manual.")
    else:
        doc.error = None
        if blurry:
            doc.notes = (doc.notes or []) + ["Gambar kurang jelas: periksa setiap angka dengan teliti. " + PHOTO_TIP]


def process_document(doc_id: int, force_type: str | None = None) -> None:
    """Dijalankan di background setelah unggah / proses ulang / ganti kategori."""
    db = SessionLocal()
    try:
        doc = db.get(Document, doc_id)
        if not doc:
            return
        doc.status = "processing"
        db.commit()
        layout = build_layout(doc.stored_path, ocr_cache_dir=pages_dir(doc))
        doc.extract_method = layout.method[:40]
        doc.raw_text = layout.text[:MAX_RAW_TEXT]
        doc.layout = layout.preview()
        doc.page_count = len(layout.pages)
        run_extraction(db, doc, layout, force_type)
        period = db.get(ReportingPeriod, doc.period_id, with_for_update=True)  # kunci periode dulu, sama seperti unggah
        if period:
            period.data_changed_at = utcnow()
        db.commit()
    except Exception as exc:  # jangan biarkan job gagal diam-diam
        log.exception("Gagal memproses dokumen %s", doc_id)
        db.rollback()
        doc = db.get(Document, doc_id)
        if doc:
            doc.status = "failed"
            doc.error = f"Gagal diproses: {exc}"[:1000]
            db.commit()
    finally:
        db.close()
