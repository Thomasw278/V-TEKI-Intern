"""Dokumen sintetis berformat resmi untuk enam sektor Annex I CBAM (Reg. (EU) 2023/956).

Setiap sektor punya satu perusahaan fiktif dengan dokumen yang memang dibutuhkan sektornya:

| Sektor     | Perusahaan                  | Sumber emisi khas yang didokumentasikan                                  |
|------------|-----------------------------|---------------------------------------------------------------------------|
| Besi & baja| PT Baja Uji Nusantara       | reduktor kokas & elektroda grafit (EAF), prekursor pig iron impor         |
| Semen      | PT Semen Uji Perkasa        | kalsinasi batu kapur (CaCO3) di kiln, bahan baku bukan Annex I            |
| Aluminium  | PT Aluminium Uji Smelter    | konsumsi anoda karbon + PFC (CF4, C2F6) dari anode effect, alumina        |
| Pupuk      | PT Pupuk Uji Nitrogen       | N2O pabrik asam nitrat, prekursor amonia impor                            |
| Hidrogen   | PT Hidrogen Uji Energi      | neraca karbon gas alam umpan + bahan bakar reformer (SMR)                 |
| Listrik    | PT Pembangkit Uji Daya      | neraca karbon batubara PLTU, energi neto dalam MWh                        |

Angka tetap (bukan acak) supaya hasil kalkulasi bisa dicek dengan tangan; setiap `DocSpec.truth` adalah kunci
jawaban pembacaan. Semua nama, alamat, nomor, dan angka fiktif.

    python -m tests.bench.cbam_docs ../docs/dokumen-uji-cbam
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from .corpus import DocSpec, num
from .render import FONT, FONT_B, _cell_number

BULAN = "Maret 2026"


@dataclass(frozen=True)
class Co:
    name: str
    address: str
    contact: str
    sign_ops: tuple[str, str]      # (jabatan, nama) penanggung jawab operasional
    sign_env: tuple[str, str]      # (jabatan, nama) penanggung jawab lingkungan / energi
    city: str


# ------------------------------------------------------------------ blok dokumen resmi
def head(co: Co) -> list[tuple]:
    return [("letterhead", co.name, co.address, co.contact)]


def sign(co: Co, date: str = "31 Maret 2026", second: bool = True) -> tuple:
    people = [co.sign_ops] + ([co.sign_env] if second else [])
    return ("sign", f"{co.city}, {date}", people)


def to_pdf_official(spec: DocSpec, path: Path) -> None:
    """A4 dengan kop surat, garis kop, tabel bergaris, catatan, dan kolom tanda tangan."""
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.add_font("dv", "", FONT)
    pdf.add_font("dv", "B", FONT_B)
    pdf.set_margins(18, 14, 18)
    pdf.add_page()
    pdf.set_auto_page_break(True, 18)
    W = pdf.w - pdf.l_margin - pdf.r_margin
    for b in spec.blocks:
        kind = b[0]
        if kind == "letterhead":
            pdf.set_font("dv", "B", 14)
            pdf.cell(W, 7, b[1], align="C", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("dv", "", 8.5)
            pdf.cell(W, 4.5, b[2], align="C", new_x="LMARGIN", new_y="NEXT")
            pdf.cell(W, 4.5, b[3], align="C", new_x="LMARGIN", new_y="NEXT")
            y = pdf.get_y() + 1.5
            pdf.set_line_width(0.8)
            pdf.line(pdf.l_margin, y, pdf.l_margin + W, y)
            pdf.set_line_width(0.2)
            pdf.line(pdf.l_margin, y + 1.2, pdf.l_margin + W, y + 1.2)
            pdf.set_y(y + 5)
        elif kind == "title":
            pdf.set_font("dv", "B", 11.5)
            pdf.cell(W, 6.5, b[1], align="C", new_x="LMARGIN", new_y="NEXT")
        elif kind == "subtitle":
            pdf.set_font("dv", "", 9)
            pdf.cell(W, 5, b[1], align="C", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
        elif kind == "para":
            pdf.set_font("dv", "", 9)
            pdf.multi_cell(W, 4.8, b[1], new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        elif kind == "note":
            pdf.set_font("dv", "", 7.8)
            pdf.set_text_color(70, 70, 70)
            pdf.multi_cell(W, 4, "Catatan: " + b[1], new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(0, 0, 0)
        elif kind == "kv":
            pdf.set_font("dv", "", 9.2)
            half = W / len(b[1])
            for k, v in b[1]:
                pdf.cell(half * 0.42, 5.8, k)
                pdf.cell(half * 0.58, 5.8, ": " + v)
            pdf.ln(5.8)
        elif kind == "table":
            headr, rows = b[1], b[2]
            lens = [max(len(str(x)) for x in [h] + [r[i] for r in rows]) + 2 for i, h in enumerate(headr)]
            ws = [W * n / sum(lens) for n in lens]
            pdf.ln(2)
            pdf.set_font("dv", "B", 8.5)
            pdf.set_fill_color(232, 238, 246)
            for w, h in zip(ws, headr):
                pdf.cell(w, 7, h, border=1, align="C", fill=True)
            pdf.ln(7)
            pdf.set_font("dv", "", 8.5)
            for r in rows:
                for w, c in zip(ws, r):
                    pdf.cell(w, 6, c, border=1, align="R" if _cell_number(c) is not None else "L")
                pdf.ln(6)
            pdf.ln(2)
        elif kind == "sign":
            place, people = b[1], b[2]
            pdf.ln(6)
            col = W / max(2, len(people))
            pdf.set_font("dv", "", 9)
            pdf.set_x(pdf.l_margin + W - col)
            pdf.cell(col, 5, place, align="C", new_x="LMARGIN", new_y="NEXT")
            x0 = pdf.l_margin + W - col * len(people)
            for i, (role, _) in enumerate(people):
                pdf.set_xy(x0 + i * col, pdf.get_y() if i else pdf.get_y())
                pdf.cell(col, 5, role, align="C")
            pdf.ln(20)
            for i, (_, name) in enumerate(people):
                pdf.set_x(x0 + i * col)
                pdf.set_font("dv", "B", 9)
                pdf.cell(col, 5, name, align="C")
            pdf.ln(5)
    pdf.output(str(path))


# ------------------------------------------------------------------ dokumen umum
def pln_bill(co: Co, unit: str, idpel: str, tarif: str, lwbp: int, wbp: int) -> DocSpec:
    return DocSpec("listrik", "pln_bill", [
        ("letterhead", "PT PLN (PERSERO)", f"UNIT INDUK DISTRIBUSI {unit}",
         "Layanan pelanggan 123 · www.pln.co.id"),
        ("title", "REKENING TAGIHAN LISTRIK"),
        ("subtitle", "Pelanggan tegangan tinggi / menengah — industri"),
        ("kv", [("Nama Pelanggan", co.name), ("ID Pelanggan", idpel)]),
        ("kv", [("Bulan Tagihan", BULAN), ("Tarif/Daya", tarif)]),
        ("table", ["Uraian", "Stand Awal", "Stand Akhir", "Faktor Kali", "Pemakaian (kWh)"],
         [["LWBP", "1.204.500", "1.234.500", "100", num(lwbp)], ["WBP", "310.200", "318.200", "100", num(wbp)]]),
        ("kv", [("Total Pemakaian", f"{num(lwbp + wbp)} kWh")]),
        ("kv", [("Tagihan Listrik", f"Rp {num((lwbp + wbp) * 1115)}")]),
        ("note", "Rekening ini merupakan bukti tagihan yang sah. Pembayaran paling lambat tanggal 20 bulan berjalan."),
    ], [{"kwh_purchased": lwbp + wbp, "billing_month": "2026-03"}])


def fuel_invoice(co: Co, no: str, fuel: str, liter: int, use: str) -> DocSpec:
    return DocSpec("bbm", "bbm_invoice", [
        ("letterhead", "PT PERTAMINA PATRA NIAGA", "Fuel Industrial & Marine — Wilayah Jawa Bagian Barat",
         "Grha Pertamina, Jakarta · NPWP 01.234.567.8-091.000"),
        ("title", "FAKTUR PENJUALAN BBM"),
        ("kv", [("No. Faktur", no), ("Tanggal", "14 Maret 2026")]),
        ("kv", [("Kepada", co.name), ("Keperluan", use)]),
        ("table", ["No", "Uraian", "Qty (Liter)", "Harga Satuan (Rp)", "Jumlah (Rp)"],
         [["1", fuel, num(liter), "13.450", num(liter * 13450)]]),
        ("kv", [("Total Bayar", "Rp " + num(liter * 13450 * 1.11))]),
        ("note", "Harga sudah termasuk PBBKB, belum termasuk PPN 11%. Barang diterima dalam keadaan baik dan cukup."),
    ], [{"fuel_type": fuel, "volume_l": liter}])


def production(co: Co, title: str, rows: list[tuple[str, str, float, str]], extra: list[tuple], note: str) -> DocSpec:
    """rows: (label, kode produk, jumlah, kode CN)."""
    blocks = head(co) + [("title", title), ("subtitle", f"Periode {BULAN}"),
                         ("kv", [("No. Dokumen", f"LP/{co.name.split()[1][:3].upper()}/03/2026"), ("Bagian", "Produksi")])]
    blocks += [("kv", [(f"Produksi {label} ({code})", f"{num(qty)} {unit}")]) for label, code, qty, unit in
               [(r[0], r[1], r[2], "MWh" if r[1] == "LISTRIK" else "ton") for r in rows]]
    blocks += extra
    blocks += [("para", "Kode CN produk: " + "; ".join(f"{r[1]} {r[3]}" for r in rows) + "."), ("note", note), sign(co)]
    return DocSpec("produksi", "produksi_resmi", blocks, [{"product_code": r[1], "product_t": r[2]} for r in rows])


def process_balance(co: Co, title: str, rows: list[tuple[str, float, float | None]], note: str) -> DocSpec:
    """rows: (jenis proses, kuantitas t, kadar karbon atau None)."""
    with_c = any(c is not None for _, _, c in rows)
    head_ = ["Jenis proses", "Kuantitas (t)"] + (["Kadar karbon"] if with_c else [])
    body = [[name, num(q, 3 if q < 10 else 0)] + ([num(c, 2) if c is not None else "-"] if with_c else [])
            for name, q, c in rows]
    truth = [{"process_type": name, "quantity_t": q, **({"carbon_fraction": c} if c is not None else {})} for name, q, c in rows]
    return DocSpec("proses", "neraca_proses", head(co) + [
        ("title", title), ("subtitle", f"Neraca bahan proses — periode {BULAN}"),
        ("kv", [("No. Dokumen", f"NBP/{co.name.split()[1][:3].upper()}/03/2026"), ("Metode", "Neraca massa")]),
        ("table", head_, body), ("note", note), sign(co)], truth)


def precursor_cert(supplier: Co, buyer: Co, material: str, cn: str, country: str, qty: float, sd: float, si: float) -> DocSpec:
    return DocSpec("material", "material_cbam_cert", head(supplier) + [
        ("title", "SERTIFIKAT EMISI TERTANAM PREKURSOR (CBAM)"),
        ("subtitle", "Communication of embedded emissions — Reg. (EU) 2023/956 Annex IV"),
        ("kv", [("No. Sertifikat", "EEC-2026-00418"), ("Penerima", buyer.name)]),
        ("kv", [("Nama material", material), ("Kode CN", cn)]),
        ("kv", [("Negara asal", country), ("Kuantitas dikirim", f"{num(qty)} t")]),
        ("kv", [("SEE langsung", f"{num(sd, 3)} t CO2e/t")]),
        ("kv", [("SEE tidak langsung", f"{num(si, 3)} t CO2e/t")]),
        ("para", "Emisi tertanam dihitung dengan data aktual instalasi dan telah diverifikasi verifikator terakreditasi."),
        sign(supplier, "5 Maret 2026", second=False)],
        [{"material_name": material, "cn_code": cn, "country": country, "quantity_t": qty,
          "see_supplier_dir": sd, "see_supplier_indir": si}])


def purchase_invoice(supplier: Co, buyer: Co, no: str, rows: list[tuple[str, str, str, float, int]], note: str) -> DocSpec:
    """rows: (nama barang, kode HS, negara asal, kuantitas t, harga per t)."""
    return DocSpec("material", "material_hs_invoice", head(supplier) + [
        ("title", "FAKTUR PEMBELIAN BAHAN BAKU"),
        ("kv", [("No. Invoice", no), ("Tanggal", "8 Maret 2026")]),
        ("kv", [("Pembeli", buyer.name), ("Pemasok", supplier.name)]),
        ("table", ["Nama Barang", "Kode HS", "Negara Asal", "Kuantitas (ton)", "Jumlah (Rp)"],
         [[n, hs, c, num(q, 2), num(q * p)] for n, hs, c, q, p in rows]),
        ("note", note)],
        [{"material_name": n, "cn_code": hs, "country": c, "quantity_t": q} for n, hs, c, q, _ in rows])


# ------------------------------------------------------------------ perusahaan
BAJA = Co("PT BAJA UJI NUSANTARA", "Jl. Raya Anyer Km 12, Cilegon, Banten 42445",
          "Telp (0254) 311 2045 · www.bajauji.co.id", ("Kepala Produksi", "Ir. Hendra Wiratama"),
          ("Manajer Energi & Lingkungan", "Siti Rahmawati, S.T."), "Cilegon")
SEMEN = Co("PT SEMEN UJI PERKASA", "Desa Sumberarum, Kerek, Tuban, Jawa Timur 62356",
           "Telp (0356) 711 220 · www.semenuji.co.id", ("Kepala Pabrik Klinker", "Ir. Bambang Sutrisno"),
           ("Manajer Lingkungan", "Dewi Anggraini, S.T., M.Sc."), "Tuban")
ALU = Co("PT ALUMINIUM UJI SMELTER", "Kawasan Industri Kuala Tanjung, Batu Bara, Sumatera Utara 21257",
         "Telp (0622) 315 700 · www.aluminiumuji.co.id", ("Kepala Reduction Plant", "Ir. Rizal Fahmi"),
         ("Manajer HSE", "Lina Marpaung, S.T."), "Kuala Tanjung")
PUPUK = Co("PT PUPUK UJI NITROGEN", "Jl. Ahmad Yani No. 1, Bontang, Kalimantan Timur 75313",
           "Telp (0548) 41 202 · www.pupukuji.co.id", ("Kepala Pabrik Asam Nitrat", "Ir. Agus Salim"),
           ("Manajer Lingkungan", "Maria Ulfa, S.Si."), "Bontang")
H2 = Co("PT HIDROGEN UJI ENERGI", "Kawasan Industri Cikampek, Karawang, Jawa Barat 41373",
        "Telp (0264) 830 410 · www.hidrogenuji.co.id", ("Kepala Unit SMR", "Ir. Dimas Prakoso"),
        ("Manajer Energi", "Ratna Kusuma, S.T."), "Karawang")
PLTU = Co("PT PEMBANGKIT UJI DAYA", "Desa Tanjung Jati, Bangsri, Jepara, Jawa Tengah 59453",
          "Telp (0291) 772 100 · www.pembangkituji.co.id", ("Manajer Operasi PLTU", "Ir. Yusuf Hidayat"),
          ("Manajer Lingkungan", "Nurul Fitri, S.T."), "Jepara")
# pemasok
JINDAL = Co("JINDAL IRON EXPORTS LTD", "Plot 14, MIDC Industrial Area, Raigad, Maharashtra, India",
            "Tel +91 22 4000 1200 · exports@jindaliron.example", ("Head of Sustainability", "Anil Mehta"), ("", ""), "Mumbai")
AMMONIA = Co("PETRONAS UJI AMMONIA SDN BHD", "Kertih Integrated Petrochemical Complex, Terengganu, Malaysia",
             "Tel +60 9 830 5000 · ammonia@petronasuji.example", ("Head of HSE", "Azlan Ismail"), ("", ""), "Kertih")
MINERAL = Co("PT MINERAL UJI SENTOSA", "Jl. Raya Gresik No. 88, Gresik, Jawa Timur", "Telp (031) 398 1100",
             ("", ""), ("", ""), "Gresik")
ALUMINA = Co("PT ALUMINA UJI INDONESIA", "Kawasan Industri Mempawah, Kalimantan Barat", "Telp (0561) 690 300",
             ("", ""), ("", ""), "Mempawah")
KATALIS = Co("PT KIMIA UJI KATALIS", "Jl. Industri Raya No. 5, Cilegon, Banten", "Telp (0254) 392 777",
             ("", ""), ("", ""), "Cilegon")
TAMBANG = Co("PT TAMBANG BATUBARA UJI", "Jl. Pelabuhan Batubara, Tanjung, Kalimantan Selatan", "Telp (0526) 202 300",
             ("", ""), ("", ""), "Tanjung")


# ------------------------------------------------------------------ set per sektor
def baja_set():
    return [
        ("01_Baja_Listrik_Tagihan_PLN.pdf", pln_bill(BAJA, "BANTEN", "532100778812", "I-4 / 30.000.000 VA", 2_400_000, 800_000)),
        ("02_Baja_BBM_Faktur_Solar.pdf", fuel_invoice(BAJA, "INV/BBM/2026/03/0412", "Solar Industri HSD", 52_000, "Forklift & crane pabrik")),
        ("03_Baja_Laporan_Produksi.pdf", production(BAJA, "LAPORAN PRODUKSI BULANAN PABRIK BAJA",
            [("Hot rolled coil", "HRC", 10000, "7208 51 20"), ("Wire rod", "WR", 3500, "7213 91 10")],
            [("kv", [("Rute produksi", "EAF + hot strip mill")])],
            "Data dari timbangan keluar gudang produk jadi, telah direkonsiliasi dengan catatan pengiriman.")),
        ("04_Baja_Neraca_Bahan_Proses.pdf", process_balance(BAJA, "NERACA BAHAN PROSES PABRIK BAJA",
            [("Reduktor kokas", 4300, 0.86), ("Elektroda grafit", 35, 0.99)],
            "Kadar karbon dari sertifikat analisis lab pemasok. Emisi CO2 = kuantitas × kadar karbon × 44/12.")),
        ("05_Baja_Sertifikat_Prekursor_PigIron.pdf", precursor_cert(JINDAL, BAJA, "Pig iron", "7201 10 11", "India", 2500, 1.85, 0.12)),
    ]


def semen_set():
    return [
        ("01_Semen_Listrik_Tagihan_PLN.pdf", pln_bill(SEMEN, "JAWA TIMUR", "532100991204", "I-4 / 60.000.000 VA", 6_000_000, 2_000_000)),
        ("02_Semen_BBM_Faktur_Solar.pdf", fuel_invoice(SEMEN, "INV/BBM/2026/03/0518", "Solar Industri HSD", 30_000, "Alat berat tambang kapur")),
        ("03_Semen_Laporan_Produksi_Klinker.pdf", production(SEMEN, "LAPORAN PRODUKSI KLINKER",
            [("Klinker", "KLINKER", 80000, "2523 10 00")], [("kv", [("Jumlah kiln", "2 unit (dry process)")])],
            "Data dari neraca kiln dan pengukuran stok silo klinker.")),
        ("04_Semen_Neraca_Kalsinasi.pdf", process_balance(SEMEN, "NERACA BAHAN PROSES KILN",
            [("Batu kapur CaCO3", 100000, None)],
            "Kalsinasi CaCO3 → CaO + CO2 melepaskan 0,440 t CO2 per ton karbonat (faktor stoikiometri).")),
        ("05_Semen_Faktur_Bahan_Baku.pdf", purchase_invoice(MINERAL, SEMEN, "INV-30412",
            [("Gipsum alam", "2520.10", "Thailand", 4000, 650_000), ("Pasir silika", "2505.10", "Indonesia", 6000, 180_000)],
            "Bahan baku pembantu kiln dan penggilingan semen.")),
    ]


def aluminium_set():
    return [
        ("01_Aluminium_Listrik_Tagihan_PLN.pdf", pln_bill(ALU, "SUMATERA UTARA", "121300456789", "I-4 / 600.000.000 VA", 220_000_000, 60_000_000)),
        ("02_Aluminium_BBM_Faktur_Solar.pdf", fuel_invoice(ALU, "INV/BBM/2026/03/0733", "Solar Industri HSD", 18_000, "Kendaraan pengangkut anoda")),
        ("03_Aluminium_Laporan_Produksi.pdf", production(ALU, "LAPORAN PRODUKSI ALUMINIUM PRIMER",
            [("Aluminium ingot", "INGOT", 20000, "7601 10 00")], [("kv", [("Teknologi sel", "Prebake 230 kA")])],
            "Data dari timbangan casthouse.")),
        ("04_Aluminium_Neraca_Anoda_PFC.pdf", process_balance(ALU, "NERACA ANODA & EMISI PFC",
            [("Anoda karbon (konsumsi neto)", 8400, 0.98), ("CF4 anode effect", 0.8, None), ("C2F6 anode effect", 0.08, None)],
            "PFC dihitung dengan metode slope (menit anode effect per sel-hari). Kadar karbon anoda dari analisis lab.")),
        ("05_Aluminium_Faktur_Alumina.pdf", purchase_invoice(ALUMINA, ALU, "INV-ALM-0310",
            [("Alumina (aluminium oksida)", "2818.20", "Indonesia", 39000, 6_500_000)],
            "Alumina smelter grade untuk sel reduksi.")),
    ]


def pupuk_set():
    return [
        ("01_Pupuk_Listrik_Tagihan_PLN.pdf", pln_bill(PUPUK, "KALIMANTAN TIMUR", "231500334455", "I-4 / 40.000.000 VA", 7_000_000, 2_000_000)),
        ("02_Pupuk_BBM_Faktur_Solar.pdf", fuel_invoice(PUPUK, "INV/BBM/2026/03/0811", "Solar Industri HSD", 12_000, "Genset darurat pabrik")),
        ("03_Pupuk_Laporan_Produksi.pdf", production(PUPUK, "LAPORAN PRODUKSI AMONIUM NITRAT",
            [("Amonium nitrat", "AN", 30000, "3102 30 10")], [("kv", [("Unit", "Asam nitrat + netralisasi")])],
            "Data dari timbangan pengantongan dan curah.")),
        ("04_Pupuk_Neraca_N2O_Asam_Nitrat.pdf", process_balance(PUPUK, "LAPORAN EMISI N2O PABRIK ASAM NITRAT",
            [("N2O asam nitrat", 45, None)],
            "N2O diukur dengan CEMS di stack setelah unit abatement katalitik (Annex IV Reg. 2023/956).")),
        ("05_Pupuk_Sertifikat_Prekursor_Amonia.pdf", precursor_cert(AMMONIA, PUPUK, "Amonia anhidrat", "2814 10 00", "Malaysia", 8000, 2.1, 0.1)),
    ]


def hidrogen_set():
    return [
        ("01_Hidrogen_Listrik_Tagihan_PLN.pdf", pln_bill(H2, "JAWA BARAT", "532200110022", "I-4 / 20.000.000 VA", 3_000_000, 1_000_000)),
        ("02_Hidrogen_BBM_Faktur_Solar.pdf", fuel_invoice(H2, "INV/BBM/2026/03/0907", "Solar Industri HSD", 8_000, "Genset darurat & boiler start-up")),
        ("03_Hidrogen_Laporan_Produksi.pdf", production(H2, "LAPORAN PRODUKSI HIDROGEN",
            [("Hidrogen", "H2", 5000, "2804 10 00")], [("kv", [("Proses", "Steam methane reforming (SMR)")])],
            "Data dari flowmeter produk hidrogen kemurnian 99,99%.")),
        ("04_Hidrogen_Neraca_Karbon_Gas_Alam.pdf", process_balance(H2, "NERACA KARBON GAS ALAM REFORMER",
            [("Gas alam umpan + bahan bakar", 16000, 0.73)],
            "Gas alam diukur dengan metering station. Kadar karbon dari analisis kromatografi gas.")),
        ("05_Hidrogen_Faktur_Katalis.pdf", purchase_invoice(KATALIS, H2, "INV-KAT-2026-07",
            [("Katalis nikel reformer", "3815.11", "Jerman", 12, 950_000_000)],
            "Penggantian katalis tabung reformer.")),
    ]


def listrik_set():
    return [
        ("01_Listrik_Tagihan_PLN_Pemakaian_Sendiri.pdf", pln_bill(PLTU, "JAWA TENGAH", "532300778899", "I-4 / 10.000.000 VA", 1_500_000, 500_000)),
        ("02_Listrik_BBM_Faktur_Solar.pdf", fuel_invoice(PLTU, "INV/BBM/2026/03/1002", "Solar Industri HSD", 120_000, "Start-up boiler PLTU")),
        ("03_Listrik_Laporan_Produksi_Energi.pdf", production(PLTU, "LAPORAN PRODUKSI ENERGI LISTRIK",
            [("Energi listrik neto", "LISTRIK", 300000, "2716 00 00")], [("kv", [("Kapasitas terpasang", "2 x 330 MW")])],
            "Energi neto = energi bruto dikurangi pemakaian sendiri, dari kWh meter transaksi.")),
        ("04_Listrik_Neraca_Batubara.pdf", process_balance(PLTU, "NERACA KARBON BATUBARA PLTU",
            [("Batubara sub-bituminus", 160000, 0.55)],
            "Batubara dari timbangan conveyor. Kadar karbon dari analisis ultimate per pengapalan.")),
        ("05_Listrik_Faktur_Batubara.pdf", purchase_invoice(TAMBANG, PLTU, "INV-BB-2026-031",
            [("Batubara sub-bituminus", "2701.12", "Indonesia", 160000, 1_100_000)],
            "Batubara kalori 4.600 kcal/kg GAR.")),
    ]


SETS = {"baja": baja_set, "semen": semen_set, "aluminium": aluminium_set, "pupuk": pupuk_set,
        "hidrogen": hidrogen_set, "listrik": listrik_set}


def build(out: Path) -> list[tuple[Path, DocSpec]]:
    made = []
    for sub, fn in SETS.items():
        folder = out / sub
        folder.mkdir(parents=True, exist_ok=True)
        for name, spec in fn():
            to_pdf_official(spec, folder / name)
            made.append((folder / name, spec))
    return made


if __name__ == "__main__":
    for p, _ in build(Path(sys.argv[1] if len(sys.argv) > 1 else "cbam-docs")):
        print(p)
