"""Korpus uji berkunci jawaban untuk mengukur akurasi klasifikasi & ekstraksi.

Setiap template menghasilkan `DocSpec`: blok isi (judul, pasangan label–nilai, tabel, paragraf)
dan kunci jawaban per item. `render.py` mengubah spec yang sama ke banyak format (PDF, foto,
scan, XLSX, XLS, CSV, DOCX, HEIC) sehingga satu kunci jawaban menguji semua jalur pembaca.

Semua nama perusahaan dan angka fiktif.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

MONTHS_ID = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
             "November", "Desember"]
MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December"]


@dataclass
class DocSpec:
    type: str | None                     # None = dokumen yang tidak termasuk 10 kategori
    template: str
    blocks: list[tuple]                  # ("title", t) | ("kv", [(label, value), ...]) | ("table", head, rows) | ("para", t)
    truth: list[dict] = field(default_factory=list)


def num(v: float, dec: int = 0, style: str = "id") -> str:
    s = f"{v:,.{dec}f}"
    if style == "id":
        s = s.replace(",", "_").replace(".", ",").replace("_", ".")
    return s


def company(rng: random.Random) -> str:
    a = rng.choice(["Sumber", "Lintas", "Mitra", "Karya", "Bumi", "Cahaya", "Sinar", "Tunas"])
    b = rng.choice(["Energi", "Riau", "Sejahtera", "Abadi", "Lestari", "Makmur", "Nusantara", "Agro"])
    c = rng.choice(["Pelalawan", "Mandiri", "Utama", "Jaya", "Perkasa", "Sentosa"])
    return f"PT {a} {b} {c}"


def ddate(rng: random.Random, month: int, year: int = 2026) -> str:
    return f"{rng.randint(1, 28)} {MONTHS_ID[month - 1]} {year}"


# ====================================================================== BBM
def bbm_invoice(rng):
    fuel = rng.choice(["Biosolar B40", "Solar Industri HSD", "Dexlite", "Biosolar B35"])
    vol = rng.choice([8000, 12500, 15000, 16000, 24000, 5200])
    price = rng.choice([13450, 14200, 12900])
    use = rng.choice(["Genset PKS", "Boiler pabrik", "Genset kantor kebun"])
    style = rng.choice(["id", "en"])
    blocks = [
        ("title", company(rng)),
        ("para", "Agen resmi BBM industri Pertamina Patra Niaga"),
        ("title", "FAKTUR PENJUALAN BBM"),
        ("kv", [("No. Faktur", f"INV/BBM/2026/{rng.randint(1, 12):02d}/{rng.randint(10, 999):04d}"),
                ("Tanggal", ddate(rng, rng.randint(1, 12)))]),
        ("kv", [("Kepada", "PT Kebun Mitra Sejahtera"), ("Keperluan", use)]),
        ("table", ["No", "Uraian", "Qty (Liter)", "Harga Satuan (Rp)", "Jumlah (Rp)"],
         [["1", fuel, num(vol, 0, style), num(price, 0, style), num(vol * price, 0, style)]]),
        ("kv", [("PPN 11%", "Rp " + num(vol * price * 0.11, 0, style)), ("Total Bayar", "Rp " + num(vol * price * 1.11, 0, style))]),
        ("para", "Barang telah diterima dalam keadaan baik dan cukup."),
    ]
    return DocSpec("bbm", "bbm_invoice", blocks, [{"fuel_type": fuel, "volume_l": vol}])


def bbm_log(rng):
    rows, truth = [], []
    units = [("Genset 500 kVA", "Biosolar B40", "genset"), ("Dump Truck BM 8812", "Biosolar B40", "truk"),
             ("Excavator PC200", "Solar", "alat berat"), ("Boiler", "Biosolar B40", "boiler"),
             ("Pick Up Operasional", "Pertalite", "kendaraan")]
    m = rng.randint(1, 12)
    for i, (unit, fuel, use) in enumerate(rng.sample(units, 4)):
        v = rng.randint(300, 9000)
        rows.append([f"{rng.randint(1, 28):02d}/{m:02d}/2026", unit, fuel, num(v), use.title()])
        truth.append({"fuel_type": fuel, "volume_l": v})
    blocks = [
        ("title", "PKS SEI RIMBA - BAGIAN TEKNIK"),
        ("title", f"LOG PEMAKAIAN BAHAN BAKAR {MONTHS_ID[m - 1].upper()} 2026"),
        ("table", ["Tanggal", "Unit", "Jenis BBM", "Pemakaian (L)", "Penggunaan"], rows),
        ("para", "Dicatat oleh petugas gudang BBM. Diperiksa oleh Asisten Teknik."),
    ]
    return DocSpec("bbm", "bbm_log", blocks, truth)


def bbm_nota(rng):
    fuel = rng.choice(["Dexlite", "Biosolar", "Pertamina Dex", "Solar"])
    vol = rng.choice([1250, 2400, 3600, 980, 4500])
    blocks = [
        ("title", "NOTA PENGISIAN BAHAN BAKAR"),
        ("kv", [("Nomor", f"NP-{rng.randint(1000, 9999)}")]),
        ("kv", [("Tanggal", ddate(rng, rng.randint(1, 12)))]),
        ("kv", [("Jenis BBM", fuel)]),
        ("kv", [("Volume", f"{num(vol)} Liter")]),
        ("kv", [("Untuk", "Genset cadangan pabrik")]),
        ("kv", [("Harga", f"Rp {num(vol * 13900)}")]),
        ("para", "Pengisian dilakukan dari tangki timbun ke genset."),
    ]
    return DocSpec("bbm", "bbm_nota", blocks, [{"fuel_type": fuel, "volume_l": vol}])


# ====================================================================== Listrik
def pln_bill(rng):
    m = rng.randint(1, 12)
    lwbp, wbp = rng.randint(150, 320) * 1000, rng.randint(40, 110) * 1000
    idpel = str(rng.randint(10 ** 11, 10 ** 12 - 1))
    blocks = [
        ("title", "PT PLN (PERSERO) UNIT INDUK DISTRIBUSI RIAU"),
        ("title", "REKENING TAGIHAN LISTRIK"),
        ("kv", [("ID Pelanggan", idpel), ("Tarif/Daya", "I-3 / 555.000 VA")]),
        ("kv", [("Bulan Tagihan", f"{MONTHS_ID[m - 1]} 2026"), ("Tanggal Cetak", ddate(rng, m % 12 + 1))]),
        ("table", ["Uraian", "Stand Awal", "Stand Akhir", "Faktor Kali", "Pemakaian (kWh)"],
         [["LWBP", num(rng.randint(10000, 50000)), num(rng.randint(60000, 90000)), "1", num(lwbp)],
          ["WBP", num(rng.randint(1000, 5000)), num(rng.randint(6000, 9000)), "1", num(wbp)]]),
        ("kv", [("Total Pemakaian", f"{num(lwbp + wbp)} kWh")]),
        ("kv", [("Tagihan Listrik", f"Rp {num((lwbp + wbp) * 1115)}")]),
    ]
    return DocSpec("listrik", "pln_bill", blocks, [{"kwh_purchased": lwbp + wbp, "billing_month": f"2026-{m:02d}"}])


def listrik_rekap(rng):
    rows, truth = [], []
    for m in range(1, rng.choice([4, 6, 12]) + 1):
        k = rng.randint(250, 420) * 1000 + rng.randint(0, 999)
        rows.append([MONTHS_ID[m - 1] + " 2026", num(k), "Rp " + num(k * 1115)])
        truth.append({"kwh_purchased": k, "billing_month": f"2026-{m:02d}"})
    blocks = [
        ("title", "REKAPITULASI PEMAKAIAN LISTRIK PLN"),
        ("kv", [("ID Pelanggan", str(rng.randint(10 ** 11, 10 ** 12 - 1)))]),
        ("table", ["Bulan", "Pemakaian (kWh)", "Tagihan (Rp)"], rows),
    ]
    return DocSpec("listrik", "listrik_rekap", blocks, truth)


def listrik_en(rng):
    m = rng.randint(1, 12)
    k = rng.randint(120, 480) * 1000 + rng.randint(0, 999)
    blocks = [
        ("title", "ELECTRICITY INVOICE"),
        ("kv", [("Customer ID", str(rng.randint(10 ** 11, 10 ** 12 - 1)))]),
        ("kv", [("Billing period", f"{MONTHS_EN[m - 1]} 2026")]),
        ("kv", [("Energy consumption", f"{num(k, 0, 'en')} kWh")]),
        ("kv", [("Amount due", f"IDR {num(k * 1115, 0, 'en')}")]),
    ]
    return DocSpec("listrik", "listrik_en", blocks, [{"kwh_purchased": k, "billing_month": f"2026-{m:02d}"}])


# ====================================================================== Pupuk
def pupuk_invoice(rng):
    items = rng.sample([("Urea", 46), ("NPK 15-15-15", 15), ("MOP", 0), ("NPK 12-12-17-2", 12), ("ZA", 21), ("Dolomit", 0)], 3)
    rows, truth = [], []
    for i, (name, n) in enumerate(items):
        kg = rng.choice([5000, 10000, 12500, 20000, 25000, 40000])
        rows.append([str(i + 1), name, num(kg), num(rng.randint(5, 12) * 1000), num(kg * 8000)])
        truth.append({"fertilizer_type": name.split()[0], "mass_kg": kg, "n_content_pct": n})
    blocks = [
        ("title", company(rng)),
        ("title", "FAKTUR PENJUALAN PUPUK"),
        ("kv", [("No. Faktur", f"FP-{rng.randint(10000, 99999)}"), ("Tanggal", ddate(rng, rng.randint(1, 12)))]),
        ("table", ["No", "Nama Barang", "Qty (Kg)", "Harga/Kg (Rp)", "Jumlah (Rp)"], rows),
        ("para", "Pupuk untuk aplikasi semester I kebun inti."),
    ]
    return DocSpec("pupuk", "pupuk_invoice", blocks, truth)


def pupuk_aplikasi(rng):
    rows, truth = [], []
    for b in rng.sample(["A01", "A02", "B11", "B12", "C05", "D21"], 4):
        ft, n = rng.choice([("Urea", 46), ("NPK 15-15-15", 15), ("MOP", 0)])
        kg = rng.randint(800, 6000)
        rows.append([b, ft, num(rng.uniform(0.5, 2.5), 2), num(kg)])
        truth.append({"fertilizer_type": ft.split()[0], "mass_kg": kg, "n_content_pct": n})
    blocks = [
        ("title", "REKAP REALISASI APLIKASI PEMUPUKAN"),
        ("kv", [("Afdeling", "II"), ("Semester", "I / 2026")]),
        ("table", ["Blok", "Jenis Pupuk", "Dosis (kg/pokok)", "Realisasi (kg)"], rows),
    ]
    return DocSpec("pupuk", "pupuk_aplikasi", blocks, truth)


def pupuk_sak(rng):
    sak = rng.choice([200, 320, 480])
    blocks = [
        ("title", "SURAT PENGANTAR BARANG"),
        ("kv", [("Nomor", f"SPB-{rng.randint(100, 999)}")]),
        ("kv", [("Nama Barang", "Pupuk Urea Pusri")]),
        ("kv", [("Jumlah", f"{sak} sak")]),
        ("para", "Kemasan 50 kg per sak. Diterima di gudang pupuk afdeling III."),
    ]
    return DocSpec("pupuk", "pupuk_sak", blocks, [{"fertilizer_type": "Urea", "mass_kg": sak * 50, "n_content_pct": 46}])


# ====================================================================== Lahan
def lahan_master(rng):
    rows, truth = [], []
    for b in rng.sample(["A01", "A02", "B07", "C12", "D03", "E15"], 4):
        ha = round(rng.uniform(18, 42), 2)
        soil = rng.choice(["Mineral", "Gambut"])
        yr = rng.randint(1998, 2015)
        rows.append([b, str(yr), num(ha, 2), soil])
        truth.append({"block": b, "area_ha": ha, "soil_type": soil.lower(), "planting_year": str(yr)})
    blocks = [
        ("title", "DATA MASTER BLOK TANAMAN KELAPA SAWIT"),
        ("kv", [("Kebun", "Sei Rimba"), ("Afdeling", "I")]),
        ("table", ["Blok", "Tahun Tanam", "Luas (Ha)", "Jenis Tanah"], rows),
    ]
    return DocSpec("lahan", "lahan_master", blocks, truth)


def lahan_kv(rng):
    ha = round(rng.uniform(800, 4500), 1)
    soil = rng.choice(["Gambut", "Mineral"])
    blocks = [
        ("title", "SURAT KETERANGAN LUAS AREAL TANAM"),
        ("para", "Yang bertanda tangan di bawah ini menerangkan bahwa areal kebun dengan data berikut:"),
        ("kv", [("Luas areal tertanam", f"{num(ha, 1)} Ha")]),
        ("kv", [("Jenis tanah", soil)]),
        ("kv", [("Tahun tanam", str(rng.randint(2000, 2012)))]),
        ("para", "Demikian surat keterangan ini dibuat untuk dipergunakan sebagaimana mestinya."),
    ]
    return DocSpec("lahan", "lahan_kv", blocks, [{"area_ha": ha, "soil_type": soil.lower()}])


# ====================================================================== Produksi
def produksi_bulanan(rng):
    tbs = rng.randint(9000, 14000)
    cpo = round(tbs * rng.uniform(0.2, 0.23), 2)
    pko = round(tbs * rng.uniform(0.02, 0.025), 2)
    m = rng.randint(1, 12)
    blocks = [
        ("title", "PKS SEI RIMBA"),
        ("title", f"LAPORAN PRODUKSI BULAN {MONTHS_ID[m - 1].upper()} 2026"),
        ("kv", [("TBS diolah", f"{num(tbs)} ton")]),
        ("kv", [("Produksi CPO", f"{num(cpo, 2)} ton")]),
        ("kv", [("Produksi PKO", f"{num(pko, 2)} ton")]),
        ("kv", [("Rendemen CPO (OER)", f"{num(cpo / tbs * 100, 2)} %")]),
        ("kv", [("Kapasitas olah", "45 ton/jam")]),
    ]
    return DocSpec("produksi", "produksi_bulanan", blocks, [{"ffb_processed_t": tbs, "cpo_t": cpo, "pko_t": pko}])


def produksi_tabel(rng):
    rows, truth = [], []
    for m in range(1, rng.choice([3, 6]) + 1):
        tbs = rng.randint(9000, 14000)
        cpo, pko = round(tbs * 0.215, 1), round(tbs * 0.022, 1)
        rows.append([MONTHS_ID[m - 1], num(tbs), num(cpo, 1), num(pko, 1), num(cpo / tbs * 100, 2)])
        truth.append({"ffb_processed_t": tbs, "cpo_t": cpo, "pko_t": pko})
    blocks = [
        ("title", "REKAP PRODUKSI PABRIK KELAPA SAWIT 2026"),
        ("table", ["Bulan", "TBS Olah (t)", "CPO (t)", "PKO (t)", "OER (%)"], rows),
    ]
    return DocSpec("produksi", "produksi_tabel", blocks, truth)


# ====================================================================== POME
def pome_lab(rng):
    cin, cout = rng.randint(42000, 62000), rng.randint(2500, 9000)
    vol = rng.randint(5000, 9000)
    blocks = [
        ("title", "LABORATORIUM LINGKUNGAN HIDUP TERAKREDITASI"),
        ("title", "LAPORAN HASIL UJI AIR LIMBAH (POME)"),
        ("kv", [("No. LHU", f"LHU/{rng.randint(100, 999)}/2026"), ("Tanggal sampling", ddate(rng, rng.randint(1, 12)))]),
        ("kv", [("Volume limbah cair bulan ini", f"{num(vol)} m3")]),
        ("table", ["Parameter", "Satuan", "Inlet", "Outlet", "Baku Mutu"],
         [["pH", "-", "4,2", "7,8", "6-9"], ["COD", "mg/L", num(cin), num(cout), "350"],
          ["BOD", "mg/L", num(cin // 2), num(cout // 3), "100"], ["TSS", "mg/L", num(rng.randint(15000, 30000)), num(rng.randint(100, 400)), "250"]]),
    ]
    return DocSpec("pome", "pome_lab", blocks, [{"volume_m3": vol, "cod_in_mgl": cin, "cod_out_mgl": cout}])


def pome_log(rng):
    rows, truth = [], []
    for m in range(1, 5):
        vol = rng.randint(5000, 9000)
        cin, cout = rng.randint(42000, 62000), rng.randint(2500, 9000)
        rows.append([MONTHS_ID[m - 1] + " 2026", num(vol), num(cin), num(cout)])
        truth.append({"volume_m3": vol, "cod_in_mgl": cin, "cod_out_mgl": cout})
    blocks = [
        ("title", "LOG BULANAN IPAL / KOLAM LIMBAH CAIR"),
        ("table", ["Bulan", "Volume POME (m3)", "COD Inlet (mg/L)", "COD Outlet (mg/L)"], rows),
    ]
    return DocSpec("pome", "pome_log", blocks, truth)


# ====================================================================== Transport
def transport_sj(rng):
    kg = rng.randint(25000, 32000)
    km = rng.choice([85, 120, 215, 340])
    blocks = [
        ("title", company(rng) + " - EKSPEDISI"),
        ("title", "SURAT JALAN ANGKUTAN CPO"),
        ("kv", [("No. Surat Jalan", f"SJ-CPO-{rng.randint(1000, 9999)}"), ("Tanggal", ddate(rng, rng.randint(1, 12)))]),
        ("kv", [("Kendaraan", "Truk tangki"), ("Nopol", "BM 8412 KC")]),
        ("kv", [("Muatan netto", f"{num(kg)} kg")]),
        ("kv", [("Jarak tempuh", f"{km} km")]),
        ("kv", [("Tujuan", "Terminal Tangki Dumai")]),
    ]
    return DocSpec("transport", "transport_sj", blocks, [{"load_t": kg / 1000, "distance_km": km}])


def transport_ritase(rng):
    rows, truth = [], []
    for i in range(1, 7):
        kg = rng.randint(27000, 31000)
        km = rng.choice([215, 215, 180])
        rows.append([str(i), f"SJ-{2600 + i}", "BM 84%02d KC" % i, num(kg), str(km), "Rp " + num(kg * 285)])
        truth.append({"load_t": kg / 1000, "distance_km": km})
    blocks = [
        ("title", "REKAP RITASE ANGKUTAN KARGO"),
        ("kv", [("Rute", "PKS Sei Rimba - Dumai"), ("Moda", "Truk tangki")]),
        ("table", ["Rit", "No. SJ", "Nopol", "Netto (Kg)", "Jarak (km)", "Biaya"], rows),
    ]
    return DocSpec("transport", "transport_ritase", blocks, truth)


def transport_bbm(rng):
    vol = rng.choice([2400, 3150, 4800])
    blocks = [
        ("title", "LAPORAN KONSUMSI BBM ARMADA ANGKUTAN"),
        ("kv", [("Moda", "Truk")]),
        ("kv", [("Jenis BBM", "Biosolar B40")]),
        ("kv", [("Konsumsi BBM", f"{num(vol)} liter")]),
        ("kv", [("Jarak tempuh total", f"{num(vol * 3)} km")]),
    ]
    return DocSpec("transport", "transport_bbm", blocks, [{"volume_l": vol, "fuel_type": "Biosolar"}])


# ====================================================================== B3
def b3_manifest(rng):
    rows, truth = [], []
    for name, code in rng.sample([("Oli Bekas", "B105d"), ("Aki Bekas", "A102d"), ("Majun Terkontaminasi", "B110d"),
                                  ("Filter Oli Bekas", "B109d"), ("Lampu TL Bekas", "B107d")], 3):
        kg = rng.randint(80, 1800)
        rows.append([name, code, num(kg), "Pengumpul berizin"])
        truth.append({"waste_type": name, "mass_t": kg / 1000})
    blocks = [
        ("title", "MANIFES ELEKTRONIK LIMBAH B3"),
        ("kv", [("No. Manifes", f"MNF-{rng.randint(1000, 9999)}"), ("Tanggal", ddate(rng, rng.randint(1, 12)))]),
        ("kv", [("Penghasil", "PT Kebun Mitra Sejahtera"), ("Pengangkut", company(rng))]),
        ("table", ["Jenis Limbah", "Kode", "Jumlah (kg)", "Pengelolaan"], rows),
    ]
    return DocSpec("b3", "b3_manifest", blocks, truth)


def b3_neraca(rng):
    rows, truth = [], []
    for name in rng.sample(["Oli Bekas", "Fly Ash", "Bottom Ash", "Kemasan B3", "Majun Terkontaminasi"], 3):
        t = round(rng.uniform(0.2, 12), 3)
        rows.append([name, num(t, 3), rng.choice(["Insinerasi", "Landfill", "Pemanfaatan"])])
        truth.append({"waste_type": name, "mass_t": t})
    blocks = [
        ("title", "NERACA LIMBAH B3 TRIWULAN I"),
        ("table", ["Jenis Limbah", "Jumlah (ton)", "Pengelolaan"], rows),
    ]
    return DocSpec("b3", "b3_neraca", blocks, truth)


# ====================================================================== Air
def air_pdam(rng):
    m3 = rng.randint(400, 3000)
    blocks = [
        ("title", "PERUMDA AIR MINUM TIRTA SIAK"),
        ("title", "TAGIHAN REKENING AIR PDAM"),
        ("kv", [("No. Sambungan", str(rng.randint(100000, 999999)))]),
        ("kv", [("Periode", f"{MONTHS_ID[rng.randint(0, 11)]} 2026")]),
        ("kv", [("Pemakaian air", f"{num(m3)} m3")]),
        ("kv", [("Total tagihan", f"Rp {num(m3 * 7500)}")]),
    ]
    return DocSpec("air", "air_pdam", blocks, [{"water_m3": m3}])


def air_sumur(rng):
    rows, truth = [], []
    for m in range(1, 5):
        v = rng.randint(9000, 22000)
        rows.append([MONTHS_ID[m - 1], num(v), "Sumur bor"])
        truth.append({"water_m3": v})
    blocks = [
        ("title", "CATATAN PENGAMBILAN AIR TANAH (SIPA)"),
        ("table", ["Bulan", "Volume pengambilan air (m3)", "Sumber"], rows),
    ]
    return DocSpec("air", "air_sumur", blocks, truth)


# ====================================================================== Material
def material_invoice(rng):
    rows, truth = [], []
    for name in rng.sample(["Kapur Tohor", "Bentonite", "Asam Fosfat", "Kaustik Soda", "Garam Industri"], 2):
        t = round(rng.uniform(5, 60), 2)
        rows.append([name, num(t, 2), "ton", num(t * 4_500_000)])
        truth.append({"material_name": name, "quantity_t": t})
    blocks = [
        ("title", company(rng)),
        ("title", "FAKTUR PEMBELIAN BAHAN BAKU / BAHAN KIMIA"),
        ("kv", [("No. PO", f"PO-{rng.randint(1000, 9999)}"), ("Pemasok", company(rng))]),
        ("table", ["Nama Material", "Kuantitas", "Satuan", "Jumlah (Rp)"], rows),
    ]
    return DocSpec("material", "material_invoice", blocks, truth)


def material_cert(rng):
    t = round(rng.uniform(50, 400), 1)
    see = round(rng.uniform(0.4, 1.6), 3)
    blocks = [
        ("title", "SERTIFIKAT PEMASOK - EMISI TERTANAM"),
        ("kv", [("Nama material", "Kapur tohor (CaO)")]),
        ("kv", [("Kuantitas dikirim", f"{num(t, 1)} t")]),
        ("kv", [("Emisi tertanam (SEE)", f"{num(see, 3)} t CO2e/t")]),
        ("kv", [("Negara asal", "Indonesia")]),
    ]
    return DocSpec("material", "material_cert", blocks, [{"quantity_t": t, "see_supplier": see}])


# Prekursor CBAM (Reg. 2025/2083): kode CN/HS, negara asal, SEE langsung & tidak langsung
STEEL = [("Slab baja karbon", "7207 12 10"), ("Billet baja", "7207 11 14"), ("Kawat baja", "7217 10 10"),
         ("Pipa baja las", "7306 30 77"), ("Plat aluminium", "7606 12 92"), ("Baut baja", "7318 15 90")]
ORIGINS = ["Tiongkok", "India", "Vietnam", "Korea Selatan", "Turki", "Malaysia"]


def material_cbam_cert(rng):
    name, cn = rng.choice(STEEL)
    t = round(rng.uniform(5, 250), 2)
    sd, si = round(rng.uniform(0.8, 2.6), 3), round(rng.uniform(0.05, 0.6), 3)
    country = rng.choice(ORIGINS)
    blocks = [
        ("title", company(rng)),
        ("title", "SERTIFIKAT EMISI TERTANAM PREKURSOR (CBAM)"),
        ("kv", [("Nama material", name), ("Kode CN", cn)]),
        ("kv", [("Negara asal", country), ("Kuantitas dikirim", f"{num(t, 2)} t")]),
        ("kv", [("SEE langsung", f"{num(sd, 3)} t CO2e/t")]),
        ("kv", [("SEE tidak langsung", f"{num(si, 3)} t CO2e/t")]),
        ("para", "Emisi tertanam dihitung dengan data aktual instalasi dan telah diverifikasi verifikator terakreditasi."),
    ]
    return DocSpec("material", "material_cbam_cert", blocks, [{"material_name": name, "cn_code": cn, "country": country,
                                                                "quantity_t": t, "see_supplier_dir": sd,
                                                                "see_supplier_indir": si}])


def material_hs_invoice(rng):
    goods = rng.sample([*STEEL, ("Kaustik soda", "2815 12 00"), ("Kapur tohor", "2522 10 00")], 3)
    rows, truth = [], []
    for name, cn in goods:
        t = round(rng.uniform(2, 80), 2)
        hs = cn.replace(" ", "")[:6]
        hs = f"{hs[:4]}.{hs[4:]}"
        country = rng.choice(ORIGINS)
        rows.append([name, hs, country, num(t, 2), num(t * 9_000_000)])
        truth.append({"material_name": name, "cn_code": hs, "country": country, "quantity_t": t})
    blocks = [
        ("title", company(rng)),
        ("title", "FAKTUR PEMBELIAN MATERIAL IMPOR"),
        ("kv", [("No. Invoice", f"INV-{rng.randint(10000, 99999)}"), ("Pemasok", company(rng))]),
        ("table", ["Nama Barang", "Kode HS", "Negara Asal", "Kuantitas (ton)", "Jumlah (Rp)"], rows),
    ]
    return DocSpec("material", "material_hs_invoice", blocks, truth)


# ====================================================================== bukan kategori
def undangan(rng):
    blocks = [
        ("title", "UNDANGAN RAPAT KOORDINASI"),
        ("kv", [("Hari/Tanggal", ddate(rng, rng.randint(1, 12))), ("Tempat", "Ruang rapat kantor besar")]),
        ("para", "Dengan hormat, bersama ini kami mengundang Bapak/Ibu untuk menghadiri rapat evaluasi kinerja "
                 "triwulan dan rencana kerja tahun depan. Mohon hadir tepat waktu."),
    ]
    return DocSpec(None, "undangan", blocks, [])


# Rantai pasok TBS: tabel pasokan bulan × pemasok (dijumlah per pemasok), master data pemasok dan perjanjian pasokan
# (bukti tanpa angka). Kolom "TBS diolah" dan luas kebun pemasok TIDAK boleh terbaca sebagai produksi/lahan sendiri.
SUPPLIERS = ["Kebun Inti", "Kop. Tani Makmur", "KUD Harapan", "KT Bina Mandiri", "Kop. Sawit Jaya", "Perorangan",
             "KUD Rezeki", "Plasma Sei Rimba"]


def material_tbs_pivot(rng):
    sups = rng.sample(SUPPLIERS, rng.randint(3, 4))
    n_m = rng.choice([6, 12])
    year = rng.choice([2025, 2026])
    totals = {s_: 0 for s_ in sups}
    rows = []
    for m in range(n_m):
        vals = [round(rng.uniform(800, 9000), 1) for _ in sups]
        for s_, v in zip(sups, vals):
            totals[s_] += v
        rows.append([f"{MONTHS_ID[m]} {year}", *[num(v, 1) for v in vals], num(sum(vals), 1)])
    blocks = [
        ("title", company(rng)),
        ("title", f"DAFTAR PASOKAN TBS PER PEMASOK {year} (TON)"),
        ("table", ["Bulan", *sups, "TBS Diolah PKS (Ton)"], rows),
    ]
    return DocSpec("material", "material_tbs_pivot", blocks,
                   [{"supplier": s_, "quantity_t": round(totals[s_], 1)} for s_ in sups])


def material_supplier_master(rng):
    rows = []
    for i, s_ in enumerate(rng.sample(SUPPLIERS, 5)):
        rows.append([f"PMS-{i + 1:03d}", s_, rng.choice(["Koperasi", "KUD", "Perorangan"]), num(rng.uniform(10, 4000), 1),
                     rng.choice(["Gambut", "Mineral"]), rng.choice(["Bersertifikat", "Belum"]), f"STDB-14.04-{rng.randint(1000, 1999)}/2022"])
    blocks = [
        ("title", "MASTER DATA PEMASOK TBS - TIER 1"),
        ("table", ["ID Pemasok", "Nama Pemasok", "Kategori", "Luas Kebun (Ha)", "Jenis Tanah", "Status ISPO", "No STDB"], rows),
    ]
    return DocSpec("material", "material_supplier_master", blocks, [])


def material_supply_contract(rng):
    sup = rng.choice(SUPPLIERS)
    blocks = [
        ("title", company(rng)),
        ("title", "PERJANJIAN JUAL BELI TANDAN BUAH SEGAR (TBS)"),
        ("kv", [("Nomor", f"{rng.randint(10, 99):03d}/PJB-TBS/XII/2025"), ("Pihak Kedua (Penjual)", sup)]),
        ("para", f"Pasal 1: PENJUAL menjual TBS hasil kebun anggota (luas terdaftar {num(rng.randint(300, 3000))} ha) kepada PEMBELI "
                 "di jembatan timbang PKS."),
        ("para", f"Pasal 2: Perkiraan pasokan {num(rng.randint(1000, 6000))} ton TBS per bulan. Berat netto = bruto - tarra."),
        ("para", "Pasal 7: PENJUAL menjamin ketertelusuran (STDB, koordinat kebun) dan bebas deforestasi setelah 2020."),
    ]
    return DocSpec("material", "material_supply_contract", blocks, [])


TEMPLATES = [bbm_invoice, bbm_log, bbm_nota, pln_bill, listrik_rekap, listrik_en, pupuk_invoice, pupuk_aplikasi, pupuk_sak,
             lahan_master, lahan_kv, produksi_bulanan, produksi_tabel, pome_lab, pome_log, transport_sj, transport_ritase,
             transport_bbm, b3_manifest, b3_neraca, air_pdam, air_sumur, material_invoice, material_cert, undangan,
             material_cbam_cert, material_hs_invoice, material_tbs_pivot, material_supplier_master,
             material_supply_contract]  # template baru di akhir supaya seed template lama tidak bergeser

# Nama berkas: netral, atau sengaja menyesatkan (menyebut kategori lain).
NEUTRAL_NAMES = ["scan_0012", "IMG_20260114_093011", "dokumen", "lampiran_3", "WhatsApp Image 2026-01-12 at 10.22.31",
                 "Doc1", "berkas_baru", "CamScanner 03-02-2026"]
MISLEADING = {"bbm": "Tagihan_Listrik_PLN", "listrik": "Faktur_Solar_BBM", "pupuk": "Laporan_Produksi_CPO",
              "lahan": "Manifest_Limbah_B3", "produksi": "Faktur_Pupuk_Urea", "pome": "Rekening_Air_PDAM",
              "transport": "Data_Blok_Lahan", "b3": "Surat_Jalan_Ekspedisi", "air": "Log_COD_POME",
              "material": "Log_Genset_Solar", None: "Faktur_Solar"}
