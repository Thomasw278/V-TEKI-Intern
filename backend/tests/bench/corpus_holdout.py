"""Template uji TERPISAH: wording, label, dan tata letak berbeda dari corpus.py.

Dipakai untuk mengukur kemampuan generalisasi pada dokumen yang belum pernah dipakai menyetel aturan.
Jangan menyetel aturan khusus untuk template di sini; bila gagal, perbaiki secara umum lalu ukur ulang
dengan template holdout baru.
"""
from __future__ import annotations

from .corpus import MONTHS_ID, DocSpec, company, ddate, num


def h_bbm_bast(rng):
    vol = rng.choice([10000, 7500, 21000])
    blocks = [
        ("title", "BERITA ACARA SERAH TERIMA"),
        ("para", "Pada hari ini telah dilakukan serah terima bahan bakar dari pemasok kepada pihak pabrik."),
        ("kv", [("Produk", "HSD (High Speed Diesel)")]),
        ("kv", [("Jumlah diterima", f"{num(vol)} Ltr")]),
        ("kv", [("Diterima di", "Tangki timbun genset PKS")]),
        ("kv", [("Pemasok", company(rng))]),
    ]
    return DocSpec("bbm", "h_bbm_bast", blocks, [{"fuel_type": "HSD", "volume_l": vol}])


def h_listrik_struk(rng):
    m = rng.randint(1, 12)
    k = rng.randint(20, 90) * 1000 + rng.randint(0, 999)
    blocks = [
        ("title", "STRUK PEMBAYARAN TAGIHAN LISTRIK"),
        ("kv", [("IDPEL", str(rng.randint(10 ** 11, 10 ** 12 - 1)))]),
        ("kv", [("Periode", f"{m:02d}/2026")]),
        ("kv", [("Pemakaian kWh", num(k))]),
        ("kv", [("Total bayar", "Rp " + num(k * 1444))]),
    ]
    return DocSpec("listrik", "h_listrik_struk", blocks, [{"kwh_purchased": k, "billing_month": f"2026-{m:02d}"}])


def h_pupuk_en(rng):
    rows, truth = [], []
    for name, n in rng.sample([("Urea", 46), ("MOP", 0), ("NPK 15-15-15", 15)], 2):
        t = rng.choice([25, 40, 60])
        rows.append([name, num(t, 0, "en"), "MT", num(t * 7_900_000, 0, "en")])
        truth.append({"fertilizer_type": name.split()[0], "mass_kg": t * 1000, "n_content_pct": n})
    blocks = [
        ("title", "DELIVERY NOTE - FERTILIZER"),
        ("kv", [("DO Number", f"DO-{rng.randint(1000, 9999)}"), ("Date", f"{rng.randint(1, 28)} March 2026")]),
        ("table", ["Product", "Quantity", "UoM", "Amount (IDR)"], rows),
    ]
    return DocSpec("pupuk", "h_pupuk_en", blocks, truth)


def h_lahan_statement(rng):
    rows, truth = [], []
    for b in rng.sample(["F01", "F02", "G10", "G11", "H05"], 3):
        ha = round(rng.uniform(20, 35), 1)
        soil = rng.choice(["Mineral", "Gambut"])
        rows.append([b, num(ha, 1), soil])
        truth.append({"block": b, "area_ha": ha, "soil_type": soil.lower()})
    blocks = [
        ("title", "AREA STATEMENT KEBUN"),
        ("table", ["Kode Blok", "Luas Tanam (ha)", "Tanah"], rows),
    ]
    return DocSpec("lahan", "h_lahan_statement", blocks, truth)


def h_produksi_harian(rng):
    tbs = round(rng.uniform(400, 600), 2)
    cpo, pk = round(tbs * 0.21, 2), round(tbs * 0.045, 2)
    blocks = [
        ("title", "LAPORAN HARIAN PABRIK (LHP)"),
        ("kv", [("Tanggal", ddate(rng, rng.randint(1, 12)))]),
        ("kv", [("TBS masuk", f"{num(tbs, 2)} ton")]),
        ("kv", [("Hasil CPO", f"{num(cpo, 2)} ton")]),
        ("kv", [("Hasil kernel", f"{num(pk, 2)} ton")]),
    ]
    return DocSpec("produksi", "h_produksi_harian", blocks, [{"ffb_processed_t": tbs, "cpo_t": cpo, "pko_t": pk}])


def h_pome_flow(rng):
    vol = rng.randint(5000, 9000)
    cin, cout = rng.randint(40000, 60000), rng.randint(2000, 6000)
    blocks = [
        ("title", "LAPORAN FLOWMETER DAN KUALITAS LIMBAH CAIR"),
        ("kv", [("Debit limbah bulanan", f"{num(vol)} m³")]),
        ("kv", [("COD masuk", f"{num(cin)} mg/L")]),
        ("kv", [("COD keluar", f"{num(cout)} mg/L")]),
    ]
    return DocSpec("pome", "h_pome_flow", blocks, [{"volume_m3": vol, "cod_in_mgl": cin, "cod_out_mgl": cout}])


def h_transport_do(rng):
    kg = rng.randint(26000, 31000)
    km = rng.choice([150, 180, 260])
    blocks = [
        ("title", "DELIVERY ORDER"),
        ("kv", [("Armada", "Truk tangki 8x4"), ("No. Polisi", "BM 9021 TU")]),
        ("kv", [("Berat bersih", f"{num(kg)} kg")]),
        ("kv", [("Jarak", f"{km} km")]),
    ]
    return DocSpec("transport", "h_transport_do", blocks, [{"load_t": kg / 1000, "distance_km": km}])


def h_b3_logbook(rng):
    rows, truth = [], []
    for name in rng.sample(["Oli Bekas", "Aki Bekas", "Majun Terkontaminasi", "Filter Oli Bekas"], 3):
        kg = rng.randint(50, 900)
        rows.append([ddate(rng, rng.randint(1, 3)), name, num(kg), "Disimpan di TPS"])
        truth.append({"waste_type": name, "mass_t": kg / 1000})
    blocks = [
        ("title", "LOGBOOK LIMBAH B3 - TPS"),
        ("table", ["Tanggal", "Jenis Limbah", "Berat (kg)", "Keterangan"], rows),
    ]
    return DocSpec("b3", "h_b3_logbook", blocks, truth)


def h_air_laporan(rng):
    v = rng.randint(1000, 5000)
    blocks = [
        ("title", "LAPORAN PEMAKAIAN AIR BERSIH"),
        ("kv", [("Bulan", f"{MONTHS_ID[rng.randint(0, 11)]} 2026")]),
        ("kv", [("Sumber", "Sumur dalam")]),
        ("kv", [("Volume air", f"{num(v)} m³")]),
    ]
    return DocSpec("air", "h_air_laporan", blocks, [{"water_m3": v}])


def h_material_en(rng):
    rows, truth = [], []
    for name in rng.sample(["Quicklime", "Bentonite clay", "Phosphoric acid"], 2):
        t = round(rng.uniform(5, 40), 1)
        rows.append([name, num(t, 1, "en"), "MT", num(t * 300, 0, "en")])
        truth.append({"material_name": name, "quantity_t": t})
    blocks = [
        ("title", "COMMERCIAL INVOICE - RAW MATERIAL"),
        ("kv", [("Supplier", company(rng)), ("Country of origin", "Malaysia")]),
        ("table", ["Description", "Qty", "Unit", "Amount (USD)"], rows),
    ]
    return DocSpec("material", "h_material_en", blocks, truth)


HOLDOUT = [h_bbm_bast, h_listrik_struk, h_pupuk_en, h_lahan_statement, h_produksi_harian, h_pome_flow, h_transport_do,
           h_b3_logbook, h_air_laporan, h_material_en]
