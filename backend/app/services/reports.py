"""Ekspor laporan: XLSX (lengkap dengan jejak data) dan XML gaya komunikasi emisi CBAM."""
from __future__ import annotations

import io
import xml.etree.ElementTree as ET

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..core.catalog import annex_i_sector
from ..models import Calculation, Company, Document, Facility, Product, ReportingPeriod

HEAD = Font(bold=True, color="FFFFFF", size=10)
HEAD_FILL = PatternFill("solid", fgColor="13432C")
TITLE = Font(bold=True, size=14, color="0E2C1F")
SUBTITLE = Font(size=10, color="57534E")
LABEL = Font(bold=True, color="2E2E2C")
THIN = Side(style="thin", color="E2DFD7")
ROW_LINE = Border(bottom=THIN)
STATUS_FILL = {"final": PatternFill("solid", fgColor="E6F3EA"), "draft": PatternFill("solid", fgColor="FDF0D5")}
STATUS_FONT = {"final": Font(bold=True, color="0F5C2A"), "draft": Font(bold=True, color="7C3A06")}
# format angka Excel: ribuan + desimal tetap, supaya laporan rapi saat dicetak
T3, T6, PCT, INT = "#,##0.000", "#,##0.000000", "0.0%", "#,##0"


def _sheet(wb: Workbook, title: str, header: list[str], rows: list[list], first: bool = False, *,
           caption: tuple[str, str] | None = None, formats: dict[int, str] | None = None,
           widths: dict[int, int] | None = None, wrap: set[int] | None = None, filters: bool = False):
    """Satu lembar laporan: kop (judul + subjudul), judul kolom, baris data, format angka, dan pengaturan cetak."""
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    head_row = 1
    if caption:
        ws.append([caption[0]])
        ws.append([caption[1]])
        ws.append([])
        ws["A1"].font, ws["A2"].font = TITLE, SUBTITLE
        head_row = 4
    ws.append(header)
    for c in ws[head_row]:
        c.font, c.fill = HEAD, HEAD_FILL
        c.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[head_row].height = 30
    for r in rows:
        ws.append(r)
    last = ws.max_row
    for row in ws.iter_rows(min_row=head_row + 1, max_row=last):
        for i, cell in enumerate(row, start=1):
            cell.border = ROW_LINE
            cell.alignment = Alignment(vertical="top", wrap_text=bool(wrap and i in wrap))
            if formats and i in formats and isinstance(cell.value, (int, float)):
                cell.number_format = formats[i]
    for i, h in enumerate(header, start=1):
        width = (widths or {}).get(i) or max([len(str(h))] + [len(str(r[i - 1])) for r in rows if i - 1 < len(r)] + [8])
        ws.column_dimensions[get_column_letter(i)].width = min(60, width + 2)
    ws.freeze_panes = f"A{head_row + 1}"
    if filters and rows:
        ws.auto_filter.ref = f"A{head_row}:{get_column_letter(len(header))}{last}"
    # cetak: lanskap, muat selebar halaman, judul kolom diulang, nomor halaman di kaki
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.print_title_rows = f"{head_row}:{head_row}"
    ws.oddFooter.left.text = "KarbonLens · &A"
    ws.oddFooter.right.text = "Halaman &P dari &N"
    return ws


def _source_label(source: str | None) -> str:
    source = source or "default"
    if source.startswith("profile:"):
        return "Profil kebutuhan"
    if source.startswith("exception:"):
        return "Permintaan pengecualian disetujui"
    return {"default": "Default katalog", "manual": "Diatur superadmin"}.get(source, source)


DOC_STATUS = {"uploaded": "Antre", "processing": "Sedang dibaca", "needs_review": "Perlu diperiksa", "validated": "Diajukan",
              "approved": "Disetujui", "rejected": "Dikembalikan", "failed": "Gagal dibaca"}
GROUP = {"direct": "Langsung", "indirect": "Tidak langsung", "upstream": "Hulu"}


def _basis(b: str | None) -> str:
    if not b:
        return ""
    return f"Nilai bawaan negara {b.split(':')[1]}" if b.startswith("country:") else "Nilai bawaan sektor"


def build_xlsx(db: Session, period: ReportingPeriod, calc: Calculation) -> bytes:
    company = db.get(Company, period.company_id)
    products = {p.code: p for p in db.scalars(select(Product).where(Product.company_id == company.id))}
    res = calc.result
    excluded = res.get("excluded", [])
    final = period.status == "locked"
    wb = Workbook()
    wb.properties.creator = "KarbonLens"
    wb.properties.title = f"Laporan emisi tertanam {company.name} {period.year}"
    sub = f"{company.name} · Periode 1 Januari – 31 Desember {period.year} · Kalkulasi v{calc.version} ({calc.gwp_set})"

    ws = _sheet(wb, "Ringkasan", ["Item", "Nilai"], [
        ["Perusahaan", company.name], ["Alamat", ", ".join(x for x in [company.address, company.city, company.province] if x) or "-"],
        ["Periode", period.year],
        ["Status laporan", f"FINAL · revisi {period.version}" if final else "DRAF · bukan untuk pelaporan resmi"],
        ["Versi kalkulasi", calc.version],
        ["Dihitung pada", calc.created_at.strftime("%d-%m-%Y %H:%M") + " UTC" if calc.created_at else "-"],
        ["Set GWP", f"IPCC {calc.gwp_set}"], ["Metode alokasi", "Ekonomi (nilai jual)" if calc.allocation_method == "economic" else "Massa"],
        ["Emisi langsung (t CO2e)", float(calc.direct_t)], ["Emisi tidak langsung (t CO2e)", float(calc.indirect_t)],
        ["Emisi hulu (t CO2e)", float(calc.upstream_t)], ["Total emisi tertanam (t CO2e)", float(calc.total_t)],
        ["CO2 biogenik, dilaporkan terpisah (t)", float(res.get("biogenic_co2_t", 0) or 0)],
        ["Kategori memakai nilai bawaan", ", ".join(res.get("defaults_used", {}).keys()) or "-"],
        ["Kategori dikecualikan (tidak berlaku)", ", ".join(x["name"] for x in excluded) or "-"],
        ["Faktor emisi draf", "Ya, ada faktor yang belum disetujui" if calc.has_draft_factors else "Tidak, semua disetujui"],
        *([["Emisi tertanam batas CBAM (t CO2e)", float(res["cbam"].get("embedded_total_t", 0))],
           ["Verifikasi data aktual (Pasal 8(1))", "Terverifikasi" if (res["cbam"].get("verification") or {}).get("verified")
            else "Belum diverifikasi"],
           ["Harga karbon dibayar (Pasal 9)", {"none": "Tidak ada (nol)", "paid": f"EUR {(res['cbam'].get('carbon_price') or {}).get('paid_eur_total', 0):,.2f}"}
            .get((res["cbam"].get("carbon_price") or {}).get("status"), "Belum dinyatakan")]] if res.get("cbam") else []),
    ], first=True, caption=("Laporan emisi tertanam produk", sub), formats={2: T3}, widths={1: 38, 2: 54}, wrap={2})
    for row in ws.iter_rows(min_row=5, max_row=ws.max_row):
        row[0].font = LABEL
        row[1].alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        if row[0].value == "Status laporan":
            key = "final" if final else "draft"
            row[1].fill, row[1].font = STATUS_FILL[key], STATUS_FONT[key]
        if row[0].value == "Total emisi tertanam (t CO2e)":
            row[0].font = row[1].font = Font(bold=True, size=12, color="0E2C1F")

    _sheet(wb, "SEE per produk", ["Kode", "Produk", "Kode CN", "Tonase (t)", "Porsi alokasi", "SEE langsung (t CO2e/t)",
                                  "SEE tidak langsung (t CO2e/t)", "SEE total (t CO2e/t)"], [
        [a["code"], a["name"], (products.get(a["code"]).cn_code if products.get(a["code"]) else "") or "-",
         a["tonnes"], a["share"], a["see_direct"], a["see_indirect"], a["see_total"]]
        for a in res.get("allocations", [])
    ], caption=("Emisi tertanam spesifik (SEE) per produk", sub), formats={4: T3, 5: PCT, 6: T6, 7: T6, 8: T6})
    _sheet(wb, "Rincian komponen", ["Komponen", "Kelompok", "Scope", "Data aktivitas", "Faktor", "Rumus", "Perhitungan",
                                    "t CO2e", "Sumber data"], [
        [ln["name"], GROUP.get(ln["group"], ln["group"]), ln["scope"], ln["activity"], ln["factor"], ln["formula"], ln["calc"],
         ln["value_t"], "Nilai bawaan" if ln["source"] == "default" else "Dokumen"]
        for ln in res.get("lines", [])
    ], caption=("Rincian komponen emisi", sub), formats={8: T3}, widths={6: 40, 7: 48}, wrap={4, 5, 6, 7})
    # "Tidak berlaku" ≠ "data tidak tersedia": kategori ini dikeluarkan dari perhitungan, bukan diisi 0
    _sheet(wb, "Kategori dikecualikan", ["Kode", "Kategori", "Alasan", "Ditetapkan oleh", "Waktu", "Asal penetapan"], [
        [x["code"], x["name"], x.get("reason") or "-", x.get("set_by") or "Default katalog",
         (x.get("set_at") or "")[:16].replace("T", " "), _source_label(x.get("source"))]
        for x in excluded
    ] or [["-", "Tidak ada kategori yang dikecualikan", "", "", "", ""]],
        caption=("Kategori yang dikecualikan dari perhitungan", "Kategori ini tidak berlaku untuk perusahaan, bukan diisi nol."),
        widths={3: 50}, wrap={3})
    cb = res.get("cbam")
    if cb:
        # pembanding menurut batas CBAM (Reg. (EU) 2023/956 Annex IV): hanya instalasi, hanya CO2, alokasi massa
        sc = cb.get("scope") or {}
        rows_cb = [["Status CBAM", {"mandatory": "WAJIB (barang Annex I)", "mixed": "SEBAGIAN wajib",
                                    "simulation": "SIMULASI (bukan barang Annex I)"}.get(sc.get("status"), "-"),
                    "-", "-", None, sc.get("note", "")]] if sc else []
        rows_cb += [[ln["name"], {"direct": "Langsung", "indirect": "Tidak langsung", "precursor": "Prekursor"}.get(ln["kind"], ln["kind"]),
                    ln["formula"], ln["calc"], ln["value_t"], "Masuk batas CBAM"] for ln in cb.get("lines", [])]
        rows_cb += [[o["name"], "-", "-", "-", o["value_t"], f"Di luar batas: {o['reason']}"] for o in cb.get("outside", [])]
        rows_cb += [["Total emisi tertanam (batas CBAM)", "-", "SEE = (AttrEm + Σ M·SEE) / AL", "-", cb.get("embedded_total_t"), "Dibulatkan ke ton utuh"]]
        rows_cb += [[f"SEE {a['code']} (dir / indir / total)", "Alokasi massa", "-",
                     f"{a['see_dir']:.5f} / {a['see_indir']:.5f}", a["see_total"],
                     f"AL {a['tonnes']:.3f} t · harga karbon dibayar EUR {a.get('carbon_price_eur_per_t', 0):,.2f}/t produk"]
                    for a in cb.get("allocations", [])]
        _sheet(wb, "Batas CBAM", ["Komponen", "Jenis", "Rumus", "Perhitungan", "t CO2e", "Keterangan"], rows_cb,
               caption=("Emisi tertanam menurut batas CBAM", cb.get("basis", "Regulasi (EU) 2023/956 Annex IV")),
               formats={5: T3}, widths={1: 40, 3: 46, 4: 40, 6: 60}, wrap={3, 4, 6})
        status_lbl = {"counted": "Dihitung", "unclassified": "Dihitung (kode CN kosong)", "excluded": "Dikeluarkan"}
        method_lbl = {"supplier": "SEE pemasok (dir/indir)", "supplier_total": "SEE pemasok total", "default": "Nilai bawaan + mark-up",
                      "none": "-"}
        if cb.get("precursors"):
            _sheet(wb, "Prekursor CBAM", ["Material", "Kode CN", "Sektor Annex I", "Negara asal", "Massa (t)", "Status", "Metode",
                                          "SEE langsung", "SEE tidak langsung", "Emisi langsung (t)", "Emisi tidak langsung (t)",
                                          "Keterangan"],
                   [[pr["name"], pr["cn_code"] or "-", pr.get("sector_name") or "-", pr["country"] or "-", pr["quantity_t"],
                     status_lbl.get(pr["status"], pr["status"]), method_lbl.get(pr["method"], pr["method"]), pr["see_dir"],
                     pr["see_indir"], pr["emb_dir_t"], pr["emb_indir_t"],
                     "; ".join(x for x in [pr["reason"], _basis(pr.get("default_basis")), *pr["notes"]] if x)]
                    for pr in cb["precursors"]],
                   caption=("Prekursor (EE_InpMat) — barang Annex I yang relevan",
                            "Reg. (EU) 2023/956 Annex IV titik 3 & 4.1"),
                   formats={5: T3, 8: "0.00000", 9: "0.00000", 10: T3, 11: T3}, widths={1: 30, 12: 60}, wrap={12})
        facs = db.scalars(select(Facility).where(Facility.company_id == company.id).order_by(Facility.id)).all()
        ver, cp = cb.get("verification") or {}, cb.get("carbon_price") or {}
        info_rows = [
            ["Registrasi operator (Pasal 10(2))", "Nama", company.name],
            ["", "Nomor registrasi (NIB/NPWP)", company.legal_id or "-"],
            ["", "Alamat", ", ".join(x for x in [company.address, company.city, company.province] if x) or "-"],
            ["", "Kegiatan ekonomi utama", company.main_activity or "-"],
            ["", "Entitas pengendali / induk", f"{company.parent_company} ({company.parent_legal_id or '-'})" if company.parent_company else "-"],
            *[["", f"Instalasi: {f.name}", f"{f.latitude:.6f}, {f.longitude:.6f}" if f.latitude is not None and f.longitude is not None
               else "Koordinat belum diisi"] for f in facs if f.type == "pabrik"],
            ["Metode (Pasal 7(2))", "Penentuan emisi", "Data aktual instalasi" if cb.get("determination") == "actual" else "Nilai bawaan"],
            ["", "Catatan", cb.get("determination_note", "")],
            ["Verifikasi (Pasal 8(1))", "Status", "Terverifikasi" if ver.get("verified") else "Belum diverifikasi"],
            ["", "Verifikator", ver.get("verifier_name") or "-"], ["", "Nomor akreditasi", ver.get("accreditation_id") or "-"],
            ["", "Tanggal laporan", ver.get("report_date") or "-"], ["", "Rujukan laporan", ver.get("report_ref") or "-"],
            ["Harga karbon dibayar (Pasal 9)", "Status", {"none": "Tidak ada (dinyatakan nol)", "paid": "Dibayar"}.get(cp.get("status"), "Belum dinyatakan")],
            ["", "Total dibayar (EUR)", cp.get("paid_eur_total", 0)], ["", "Emisi yang dikenai (t CO2e)", cp.get("covered_t", 0)],
            ["", "Harga efektif rata-rata (EUR/t CO2e)", cp.get("effective_eur_per_t", 0)],
            *[["", f"{e.get('instrument')} · {e.get('country')}",
               f"({e.get('price_per_t')} − {e.get('rebate_per_t')}) {e.get('currency')}/t ÷ kurs {e.get('fx_per_eur') or 1} × "
               f"{e.get('covered_t')} t = EUR {e.get('paid_eur', 0):,.2f} · bukti: {e.get('evidence') or '-'} · disertifikasi "
               f"{e.get('certifier_name') or '-'} ({e.get('certifier_contact') or '-'})"] for e in cp.get("entries", [])],
        ]
        _sheet(wb, "Data CBAM", ["Kelompok", "Item", "Nilai"], info_rows,
               caption=("Data operator, verifikasi, dan harga karbon", "Reg. (EU) 2023/956"),
               formats={3: "#,##0.00"}, widths={1: 30, 2: 36, 3: 80}, wrap={3})
        ce = cb.get("certificates")
        if ce:
            price = ce.get("price_eur")
            cert_rows = [
                ["Ringkasan", "Satuan", ce["unit"]],
                ["", "Tahun periode", ce.get("year") or "-"],
                ["", "Status", "Wajib bagi importir (barang Annex I)" if ce["mandatory"] else "Ilustrasi sukarela (bukan barang Annex I)"],
                ["Perhitungan (Pasal 6(2)(c))", "1. Emisi tertanam = sertifikat sebelum penyesuaian", ce["gross"]],
                ["", "2. Porsi kewajiban setelah alokasi gratis (Pasal 31)",
                 f"{ce['obligation_share'] * 100:.1f}% ({'diisi manual' if ce['obligation_share_source'] == 'manual' else 'jadwal tahunan'})"],
                ["", "3. Setelah penyesuaian Pasal 31", ce["adjusted"]],
                ["", "4. Pengurangan harga karbon dibayar (Pasal 9)", ce["price_reduction"]],
                ["", "5. Sertifikat yang diserahkan importir", ce["net"]],
                ["Biaya (Pasal 21)", "Harga sertifikat (EUR)", price if price is not None else "Belum diisi"],
                ["", "Perkiraan biaya bersih (EUR)", ce.get("cost_eur") if ce.get("cost_eur") is not None else "-"],
                ["", "Biaya tanpa penyesuaian (EUR)", ce.get("cost_gross_eur") if ce.get("cost_gross_eur") is not None else "-"],
                ["Saldo triwulan (Pasal 22(2))", "Minimum akhir T1 · T2 · T3 · T4", " · ".join(f"{q:,}" for q in ce["quarterly_min"])],
                ["Tenggat", "Deklarasi & penyerahan (Pasal 6, 22)", ce["deadlines"].get("declaration_surrender") or "-"],
                ["", "Permintaan pembelian kembali (Pasal 23)", f"{ce['deadlines'].get('repurchase_request') or '-'} · {ce['deadlines']['repurchase_limit']}"],
                ["", "Pembatalan (Pasal 24)", ce["deadlines"]["cancellation"]],
                *[["Catatan" if i == 0 else "", "", n] for i, n in enumerate(ce.get("notes") or [])],
            ]
            _sheet(wb, "Sertifikat CBAM", ["Kelompok", "Item", "Nilai"], cert_rows,
                   caption=("Estimasi sertifikat CBAM — 1 sertifikat = 1 t CO2e", "Reg. (EU) 2023/956 Pasal 3(24), 6, 9, 21–24, 31"),
                   formats={3: "#,##0.##"}, widths={1: 28, 2: 50, 3: 60}, wrap={3})
            _sheet(wb, "Sertifikat per produk", ["Kode", "Produk", "Produksi (t)", "Sertifikat per t produk",
                                                 "Total sebelum penyesuaian", "Setelah Pasal 31"],
                   [[p_["code"], p_["name"], p_["tonnes"], p_["certificates_per_t"], p_["gross"], p_["adjusted"]]
                    for p_ in ce["per_product"]],
                   caption=("Sertifikat CBAM per produk", "Sertifikat per t produk = SEE total (t CO2e/t)"),
                   formats={3: T3, 4: "0.00000", 5: "#,##0", 6: "#,##0"}, widths={2: 30})
    _sheet(wb, "Faktor emisi", ["Kode", "Nilai", "Satuan", "Status", "Versi", "Sumber"], [
        [k, float(v["value"]), v["unit"], "Disetujui" if v["status"] == "approved" else "Draf", v["version"], v["source"]]
        for k, v in (calc.factors_snapshot or {}).items()
    ], caption=("Faktor emisi yang dipakai", sub), formats={2: "#,##0.########"}, widths={6: 44}, wrap={6})
    docs = db.scalars(select(Document).where(Document.period_id == period.id).options(selectinload(Document.fields))
                      .order_by(Document.type_code, Document.id)).all()
    rows = []
    for d in docs:
        for f in d.fields:
            value = float(f.value_num) if f.value_num is not None else f.value_text
            rows.append([d.id, d.original_name, d.type_code or "-", DOC_STATUS.get(d.status, d.status), f.item + 1 if f.item else 1,
                         f.label, value, f.unit or "", float(f.confidence or 0), "Ya" if f.confirmed else "Tidak",
                         f.page + 1 if f.page is not None else "", (f.snippet or "")[:200]])
    _sheet(wb, "Data aktivitas", ["ID dok", "Berkas", "Kategori", "Status", "Baris", "Field", "Nilai", "Satuan", "Keyakinan",
                                  "Dikonfirmasi", "Hal.", "Kutipan sumber"], rows,
           caption=("Jejak data: setiap angka beserta dokumen sumbernya", sub), formats={7: "#,##0.###", 9: "0%"},
           widths={2: 28, 12: 50}, wrap={12}, filters=True)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _txt(parent: ET.Element, tag: str, value, **attrs) -> ET.Element:
    el = ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})
    el.text = "" if value is None else str(value)
    return el


def build_xml(db: Session, period: ReportingPeriod, calc: Calculation) -> bytes:
    """Komunikasi emisi tertanam dari operator ke deklaran CBAM, memakai angka BATAS CBAM.

    Mengikuti isi yang diminta Reg. (EU) 2023/956: identitas operator dan
    instalasi (Pasal 10(2)), SEE langsung/tidak langsung per barang (Annex IV titik 3), prekursor yang dihitung dan
    dikeluarkan beserta metodenya (Annex V titik 2(e), Annex VI titik 2(k)(iii)), status verifikasi (Pasal 8(1)), dan
    harga karbon dibayar (Pasal 9, 10(5)(d)). Jejak karbon produk (kebun → pabrik) TIDAK ditulis di sini karena di luar
    batas CBAM; angkanya ada di ekspor XLSX sebagai pembanding.

    Catatan: ini BUKAN skema XSD resmi registri CBAM; sesuaikan dengan format yang diminta importir/registri.
    """
    company = db.get(Company, period.company_id)
    products = {p.code: p for p in db.scalars(select(Product).where(Product.company_id == company.id))}
    facilities = db.scalars(select(Facility).where(Facility.company_id == company.id).order_by(Facility.id)).all()
    cb = (calc.result or {}).get("cbam") or {}
    root = ET.Element("EmissionsCommunication", {
        "version": "2.0", "status": "final" if period.status == "locked" else "draft",
        "basis": "Regulation (EU) 2023/956",
    })

    op = ET.SubElement(root, "Operator")
    for tag, val in [("Name", company.name), ("RegistrationNumber", company.legal_id), ("Address", company.address),
                     ("City", company.city), ("Region", company.province), ("Country", "ID"),
                     ("PostalCode", company.postal_code), ("Phone", company.phone), ("MainActivity", company.main_activity)]:
        _txt(op, tag, val or "")
    if company.parent_company:
        parent = ET.SubElement(op, "ControllingEntity")
        _txt(parent, "Name", company.parent_company)
        _txt(parent, "RegistrationNumber", company.parent_legal_id or "")
    insts = ET.SubElement(root, "Installations")
    for f in [x for x in facilities if x.type == "pabrik"] or facilities:
        inst = ET.SubElement(insts, "Installation", type=f.type)
        _txt(inst, "Name", f.name)
        _txt(inst, "Address", f.address or company.address or "")
        _txt(inst, "Latitude", f"{f.latitude:.6f}" if f.latitude is not None else "")
        _txt(inst, "Longitude", f"{f.longitude:.6f}" if f.longitude is not None else "")
        _txt(inst, "MainActivity", company.main_activity or "")

    rp = ET.SubElement(root, "ReportingPeriod")
    _txt(rp, "Start", f"{period.year}-01-01")
    _txt(rp, "End", f"{period.year}-12-31")
    _txt(rp, "Revision", period.version)

    ver = cb.get("verification") or {}
    meth = ET.SubElement(root, "Methodology")
    _txt(meth, "Basis", cb.get("basis", ""))
    _txt(meth, "Determination", cb.get("determination", "actual"))
    _txt(meth, "SystemBoundary", "Installation, aligned with EU ETS (Art. 7(7)(a)); mobile sources, plantation and "
                                 "transport excluded")
    _txt(meth, "GreenhouseGases", "CO2")
    _txt(meth, "AllocationMethod", cb.get("allocation", "mass"))
    _txt(meth, "CalculationVersion", calc.version)
    v = ET.SubElement(meth, "Verification", status=ver.get("status", "unverified"))
    for tag, key in [("VerifierName", "verifier_name"), ("AccreditationId", "accreditation_id"),
                     ("ReportDate", "report_date"), ("ReportReference", "report_ref")]:
        _txt(v, tag, ver.get(key, ""))

    cp = cb.get("carbon_price") or {}
    goods = ET.SubElement(root, "Goods")
    for a in cb.get("allocations", []):
        p = products.get(a["code"])
        cn = (p.cn_code if p else "") or ""
        sector, _ = annex_i_sector(cn) if cn else (None, "")
        g = ET.SubElement(goods, "Good", annexI=str(bool(sector)).lower())
        _txt(g, "ProductCode", a["code"])
        _txt(g, "Name", a["name"])
        _txt(g, "CNCode", cn)
        _txt(g, "ActivityLevelTonnes", f"{a['tonnes']:.3f}")
        _txt(g, "AllocationShare", f"{a['share']:.5f}")
        _txt(g, "SpecificEmbeddedEmissionsDirect", f"{a['see_dir']:.5f}", unit="tCO2e/t")
        _txt(g, "SpecificEmbeddedEmissionsIndirect", f"{a['see_indir']:.5f}", unit="tCO2e/t")
        _txt(g, "SpecificEmbeddedEmissionsTotal", f"{a['see_total']:.5f}", unit="tCO2e/t")
        _txt(g, "CarbonPricePaidPerTonneGood", f"{a.get('carbon_price_eur_per_t', 0):.2f}", unit="EUR/t")

    tot = ET.SubElement(root, "InstallationTotals", unit="tCO2e", rounding="whole tonnes")
    for tag, key in [("AttributedDirect", "attr_dir_t"), ("AttributedIndirect", "attr_indir_t"),
                     ("PrecursorsDirect", "precursor_dir_t"), ("PrecursorsIndirect", "precursor_indir_t"),
                     ("EmbeddedDirect", "embedded_dir_t"), ("EmbeddedIndirect", "embedded_indir_t"),
                     ("EmbeddedTotal", "embedded_total_t")]:
        _txt(tot, tag, cb.get(key, 0))

    precs = ET.SubElement(root, "Precursors")
    for pr in cb.get("precursors", []):
        el = ET.SubElement(precs, "Precursor", counted=str(pr["status"] != "excluded").lower(), method=pr["method"])
        _txt(el, "Name", pr["name"])
        _txt(el, "CNCode", pr["cn_code"])
        _txt(el, "Sector", pr.get("sector") or "")
        _txt(el, "CountryOfOrigin", pr["country"])
        _txt(el, "MassTonnes", f"{pr['quantity_t']:.3f}")
        _txt(el, "SEEDirect", f"{pr['see_dir']:.5f}", unit="tCO2e/t")
        _txt(el, "SEEIndirect", f"{pr['see_indir']:.5f}", unit="tCO2e/t")
        if pr.get("markup") is not None:
            _txt(el, "DefaultValueMarkUp", f"{pr['markup']:.4f}")
        if pr.get("default_basis"):
            # country:XX = nilai bawaan negara asal; sector = nilai bawaan sektor (Annex IV titik 4.1)
            _txt(el, "DefaultValueBasis", pr["default_basis"])
        if pr.get("reason"):
            _txt(el, "Note", pr["reason"])

    cpe = ET.SubElement(root, "CarbonPricePaid", status=cp.get("status", "unset"))
    _txt(cpe, "TotalPaidEUR", f"{cp.get('paid_eur_total', 0):.2f}")
    _txt(cpe, "CoveredEmissions", f"{cp.get('covered_t', 0):.3f}", unit="tCO2e")
    _txt(cpe, "EffectivePriceEURPerTonne", f"{cp.get('effective_eur_per_t', 0):.2f}")
    for e in cp.get("entries", []):
        it = ET.SubElement(cpe, "Instrument")
        for tag, key in [("Country", "country"), ("Name", "instrument"), ("Currency", "currency"),
                         ("PricePerTonne", "price_per_t"), ("RebatePerTonne", "rebate_per_t"),
                         ("ExchangeRatePerEUR", "fx_per_eur"), ("CoveredEmissions", "covered_t"),
                         ("EffectivePriceEURPerTonne", "effective_eur_per_t"), ("PaidEUR", "paid_eur"),
                         ("Evidence", "evidence"), ("CertifiedBy", "certifier_name"), ("CertifierContact", "certifier_contact")]:
            _txt(it, tag, e.get(key) if e.get(key) is not None else "")

    if cb.get("scope"):
        sce = ET.SubElement(root, "CBAMScope", status=cb["scope"]["status"])
        sce.text = cb["scope"]["note"]
    ce = cb.get("certificates")
    if ce:
        cel = ET.SubElement(root, "CBAMCertificates", unit="1 certificate = 1 tCO2e (Art. 3(24))",
                            mandatory=str(ce["mandatory"]).lower())
        _txt(cel, "ReportingYear", ce.get("year") or "")
        _txt(cel, "GrossCertificates", ce["gross"])
        _txt(cel, "ObligationShare", f"{ce['obligation_share']:.4f}", source=ce["obligation_share_source"], basis="Art. 31")
        _txt(cel, "AdjustedCertificates", ce["adjusted"])
        _txt(cel, "CarbonPriceReduction", f"{ce['price_reduction']:.2f}", basis="Art. 9")
        _txt(cel, "NetCertificates", ce["net"])
        if ce.get("price_eur") is not None:
            _txt(cel, "CertificatePriceEUR", f"{ce['price_eur']:.2f}", basis="Art. 21")
            _txt(cel, "EstimatedCostEUR", f"{ce.get('cost_eur') or 0:.2f}")
        q = ET.SubElement(cel, "QuarterlyMinimumHolding", basis="Art. 22(2)")
        for i, v in enumerate(ce["quarterly_min"], 1):
            _txt(q, "Quarter", v, n=i)
        for p_ in ce["per_product"]:
            _txt(cel, "Good", p_["gross"], code=p_["code"], certificatesPerTonne=f"{p_['certificates_per_t']:.5f}",
                 adjusted=p_["adjusted"])

    outside = ET.SubElement(root, "OutsideBoundary", note="Informational only; not part of embedded emissions")
    for o in cb.get("outside", []):
        _txt(outside, "Item", f"{o['value_t']:.3f}", name=o["name"], reason=o["reason"], unit="tCO2e")
    excluded = calc.result.get("excluded", [])
    if excluded:
        ex = ET.SubElement(root, "ExcludedCategories")
        for x in excluded:
            attrs = {"code": x["code"], "name": x["name"]}
            if x.get("set_by"):
                attrs["setBy"] = x["set_by"]
            if x.get("set_at"):
                attrs["setAt"] = x["set_at"]
            ET.SubElement(ex, "Category", attrs).text = x.get("reason") or ""
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
