"""Katalog 10 jenis dokumen, skema field, dan faktor emisi bawaan.

Modul ini murni Python (tanpa database) sehingga bisa dipakai oleh
mesin hitung, ekstraksi, validasi, maupun seed database.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    unit: str = ""
    kind: str = "number"  # number | text
    required: bool = True
    default: str | None = None


@dataclass(frozen=True)
class DocType:
    code: str
    no: int
    name: str
    required: bool
    scope: str
    description: str
    keywords: tuple[str, ...]
    fields: tuple[FieldSpec, ...] = field(default_factory=tuple)
    # aturan pengaman kebutuhan per perusahaan (lihat services/requirements.py)
    can_exclude: bool = True    # boleh berstatus "Tidak berlaku"
    has_default: bool = False   # punya nilai bawaan literatur bila dokumen tidak ada
    scope12: bool = False       # memengaruhi Scope 1/2 → perubahan status wajib beralasan

    @property
    def default_status(self) -> str:
        return "required" if self.required else "optional"

    def field(self, key: str) -> FieldSpec | None:
        return next((f for f in self.fields if f.key == key), None)


DOC_TYPES: tuple[DocType, ...] = (
    DocType(
        "material", 1, "Pasokan material", True, "Prekursor / hulu",
        "Faktur pembelian, surat jalan, sertifikat pemasok dengan nilai SEE.",
        ("surat jalan", "purchase order", "faktur pembelian", "material", "bahan baku", "sertifikat pemasok", "see pemasok", "prekursor"),
        (
            FieldSpec("material_name", "Nama material", kind="text"),
            FieldSpec("quantity_t", "Kuantitas", "t"),
            FieldSpec("supplier", "Pemasok", kind="text", required=False),
            FieldSpec("country", "Negara asal", kind="text", required=False),
            # kode CN menentukan apakah material termasuk barang Annex I (prekursor CBAM) — Reg. 2023/956 Annex I titik 3
            FieldSpec("cn_code", "Kode CN / HS", kind="text", required=False),
            FieldSpec("see_supplier", "SEE pemasok", "t CO2e/t", required=False),
            # SEE langsung & tidak langsung dipisah (Methodology Act Eq. 57–58)
            FieldSpec("see_supplier_dir", "SEE pemasok langsung", "t CO2e/t", required=False),
            FieldSpec("see_supplier_indir", "SEE pemasok tidak langsung", "t CO2e/t", required=False),
        ),
    ),
    DocType(
        "listrik", 2, "Energi & listrik", True, "Scope 2",
        "Tagihan PLN, catatan meter genset, catatan penjualan listrik.",
        ("pln", "kwh", "tagihan listrik", "rekening listrik", "id pelanggan", "lwbp", "wbp", "genset"),
        (
            FieldSpec("kwh_purchased", "kWh dibeli", "kWh"),
            FieldSpec("billing_month", "Bulan tagihan", kind="text"),
            FieldSpec("kwh_sold", "kWh dijual", "kWh", required=False),
            FieldSpec("customer_id", "ID pelanggan", kind="text", required=False),
        ),
        scope12=True,
    ),
    DocType(
        "bbm", 3, "BBM energi fosil", True, "Scope 1",
        "Faktur solar, stok BBM, log genset dan kendaraan.",
        ("solar", "biosolar", "bbm", "hsd", "dexlite", "pertalite", "bensin", "b40", "b35", "spbu", "liter"),
        (
            FieldSpec("fuel_type", "Jenis BBM", kind="text"),
            FieldSpec("volume_l", "Volume", "L"),
            FieldSpec("usage", "Penggunaan", kind="text", required=False),
        ),
        scope12=True,
    ),
    DocType(
        "pupuk", 4, "Pupuk aplikasi kebun", True, "Scope 1 · N2O",
        "Faktur pupuk, rekap aplikasi per blok, tandan kosong.",
        ("pupuk", "npk", "urea", "mop", "kcl", "dolomit", "aplikasi pupuk", "tandan kosong", "tankos"),
        (
            FieldSpec("fertilizer_type", "Jenis pupuk", kind="text"),
            FieldSpec("mass_kg", "Massa pupuk", "kg"),
            FieldSpec("n_content_pct", "Kadar N", "%"),
            FieldSpec("organic_mass_t", "Pupuk organik (tankos)", "t", required=False),
            FieldSpec("organic_n_pct", "Kadar N organik", "%", required=False),
        ),
        scope12=True,
    ),
    DocType(
        "lahan", 5, "Lahan kebun & panen", True, "Scope 1 · lahan",
        "Master blok tanam, rekap panen TBS, data jenis tanah.",
        ("blok", "afdeling", "luas", "hektar", "tahun tanam", "panen", "gambut", "tanah mineral"),
        (
            FieldSpec("block", "Blok", kind="text", required=False),
            FieldSpec("area_ha", "Luas", "ha"),
            FieldSpec("soil_type", "Jenis tanah", kind="text"),
            FieldSpec("ffb_harvested_t", "TBS dipanen", "t", required=False),
            FieldSpec("planting_year", "Tahun tanam", kind="text", required=False),
        ),
        scope12=True,
    ),
    DocType(
        "produksi", 6, "Pabrik & produksi", True, "Pembagi SEE",
        "Rekap produksi, tiket timbangan, laporan harian pabrik.",
        ("produksi", "tbs diolah", "tbs olah", "cpo", "pko", "kernel", "rendemen", "timbangan", "laporan harian"),
        (
            FieldSpec("ffb_processed_t", "TBS diolah", "t"),
            FieldSpec("cpo_t", "CPO", "t", required=False),
            FieldSpec("pko_t", "PKO", "t", required=False),
            FieldSpec("product_code", "Kode produk lain", kind="text", required=False),
            FieldSpec("product_t", "Tonase produk lain", "t", required=False),
        ),
        can_exclude=False,
    ),
    DocType(
        "pome", 7, "Limbah cair (POME)", True, "Scope 1 · CH4",
        "Log volume POME, laporan lab COD, catatan biogas.",
        ("pome", "cod", "limbah cair", "kolam", "ipal", "biogas", "inlet", "outlet"),
        (
            FieldSpec("volume_m3", "Volume POME", "m3"),
            FieldSpec("cod_in_mgl", "COD masuk", "mg/L"),
            FieldSpec("cod_out_mgl", "COD keluar", "mg/L"),
            FieldSpec("biogas_m3", "Biogas tertangkap", "m3", required=False),
            FieldSpec("ch4_fraction", "Fraksi CH4 biogas", "", required=False),
        ),
        has_default=True, scope12=True,
    ),
    DocType(
        "transport", 8, "Transportasi & logistik", False, "Hulu / hilir",
        "Surat jalan, manifest, invoice ekspedisi.",
        ("ekspedisi", "manifest", "angkutan", "truk", "jarak", "km", "ritase", "logistik"),
        (
            FieldSpec("volume_l", "Kuantitas BBM", "L", required=False),
            FieldSpec("fuel_type", "Jenis BBM", kind="text", required=False, default="solar"),
            FieldSpec("load_t", "Muatan", "t", required=False),
            FieldSpec("distance_km", "Jarak", "km", required=False),
            FieldSpec("mode", "Moda", kind="text", required=False),
        ),
    ),
    DocType(
        "b3", 9, "Limbah padat & B3", False, "Scope 1 / 3",
        "Manifest B3, neraca limbah, berita acara pengolahan.",
        ("b3", "limbah padat", "manifest limbah", "insinerasi", "landfill", "neraca limbah", "oli bekas"),
        (
            FieldSpec("waste_type", "Jenis limbah", kind="text", required=False),
            FieldSpec("mass_t", "Massa", "t"),
            FieldSpec("treatment", "Metode olah", kind="text", required=False),
        ),
        scope12=True,
    ),
    DocType(
        "air", 10, "Air & bukti pendukung", False, "Pemeriksa silang",
        "Meter air, izin pengambilan air, laporan lab.",
        ("air", "pdam", "sumur", "debit", "pengambilan air", "water"),
        (
            FieldSpec("water_m3", "Air diambil", "m3"),
            FieldSpec("source", "Sumber", kind="text", required=False),
        ),
    ),
    DocType(
        "proses", 11, "Emisi proses industri", False, "Scope 1 — proses",
        "Neraca bahan proses: karbonat yang dikalsinasi, reduktor/elektroda karbon, pengukuran N2O, PFC (CF4/C2F6).",
        ("kalsinasi", "klinker", "batu kapur", "limestone", "kokas", "reduktor", "anoda", "elektroda", "n2o", "asam nitrat",
         "pfc", "cf4", "c2f6", "anode effect", "neraca bahan proses"),
        (
            FieldSpec("process_type", "Jenis proses", kind="text"),
            FieldSpec("material_name", "Bahan / gas", kind="text", required=False),
            FieldSpec("quantity_t", "Kuantitas bahan atau gas", "t"),
            FieldSpec("carbon_fraction", "Kadar karbon (reduktor)", "-", required=False),
        ),
        scope12=True,
    ),
)

DOC_TYPE_BY_CODE = {d.code: d for d in DOC_TYPES}


@dataclass(frozen=True)
class FactorSpec:
    code: str
    name: str
    value: Decimal
    unit: str
    source: str
    approved: bool  # status bawaan saat perusahaan dibuat


# PENTING: nilai bertanda [VERIFIKASI] adalah placeholder yang harus
# diganti/disetujui reviewer dengan sumber resmi terbaru sebelum laporan final.
DEFAULT_FACTORS: tuple[FactorSpec, ...] = (
    # Faktor bahan bakar diturunkan dari IPCC 2006 Vol. 2: EF per liter = EF (kg CO2/TJ) × NCV (TJ/Gg) × densitas
    FactorSpec("diesel_co2", "Solar / diesel — CO2", Decimal("2.68"), "kg CO2/L",
               "IPCC 2006 Vol. 2 Bab 1 Tabel 1.2 & Bab 2 Tabel 2.2: 74.100 kg CO2/TJ × NCV 43,0 TJ/Gg × densitas 0,84 kg/L", True),
    FactorSpec("gasoline_co2", "Bensin — CO2", Decimal("2.30"), "kg CO2/L",
               "IPCC 2006 Vol. 2 Bab 1 Tabel 1.2 & Bab 2 Tabel 2.2: 69.300 kg CO2/TJ × NCV 44,3 TJ/Gg × densitas 0,75 kg/L", False),
    FactorSpec("fuel_oil_co2", "Minyak bakar (MFO/residu) — CO2", Decimal("2.94"), "kg CO2/L",
               "IPCC 2006 Vol. 2 Bab 1 Tabel 1.2 & Bab 2 Tabel 2.2: residual fuel oil 77.400 kg CO2/TJ × NCV 40,4 TJ/Gg "
               "× densitas 0,94 kg/L", True),
    FactorSpec("lpg_co2", "LPG — CO2", Decimal("1.61"), "kg CO2/L",
               "IPCC 2006 Vol. 2 Bab 1 Tabel 1.2 & Bab 2 Tabel 2.2: LPG 63.100 kg CO2/TJ × NCV 47,3 TJ/Gg "
               "× densitas cair 0,54 kg/L", True),
    FactorSpec("grid_ef", "Faktor emisi jaringan listrik", Decimal("0.87"), "t CO2/MWh",
               "Nilai awal. Ganti dengan faktor emisi sistem interkoneksi terbaru dari Ditjen Ketenagalistrikan KESDM; "
               "untuk pelaporan CBAM pakai nilai bawaan Indonesia di Default Values Act CBAM", False),
    FactorSpec("ef1_n2o", "N2O langsung EF1", Decimal("0.01"), "kg N2O-N/kg N",
               "IPCC 2019 Refinement Vol. 4 Bab 11 Tabel 11.1 (EF1 agregat untuk input N)", True),
    FactorSpec("urea_c", "Urea — fraksi C", Decimal("0.20"), "t C/t urea",
               "IPCC 2006 Vol. 4 Bab 11 Persamaan 11.13 (faktor emisi urea 0,20 t C/t)", True),
    FactorSpec("pome_bo", "Bo POME", Decimal("0.25"), "kg CH4/kg COD",
               "IPCC 2006 Vol. 5 Bab 6 Tabel 6.2 (kapasitas produksi CH4 maksimum air limbah industri)", True),
    FactorSpec("pome_mcf", "MCF kolam anaerob", Decimal("0.8"), "-",
               "IPCC 2006 Vol. 5 Bab 6 Tabel 6.8 (laguna anaerob dalam, kedalaman > 2 m)", False),
    FactorSpec("pome_m3_per_t_ffb", "Nilai bawaan volume POME", Decimal("0.6"), "m3/t TBS",
               "Nilai tengah rasio POME industri sawit (kisaran umum 0,5–0,75 m3/t TBS). Ganti dengan data flowmeter pabrik", False),
    FactorSpec("pome_dcod_default", "Nilai bawaan ΔCOD POME", Decimal("45"), "kg COD/m3",
               "Asumsi COD masuk ±50.000 mg/L dengan penyisihan ±90% di kolam. Ganti dengan hasil uji laboratorium inlet/outlet", False),
    FactorSpec("biogas_ch4_fraction", "Fraksi CH4 biogas bawaan", Decimal("0.6"), "-",
               "Kandungan CH4 tipikal biogas POME (55–65%). Ganti dengan hasil analisis gas", False),
    FactorSpec("peat_co2", "Emisi gambut terdrainase (sawit)", Decimal("40.3"), "t CO2/ha/thn",
               "IPCC 2013 Wetlands Supplement Bab 2 Tabel 2.1: 11 t CO2-C/ha/thn (sawit, gambut tropis terdrainase) × 44/12", False),
    FactorSpec("truck_tkm", "Truk diesel", Decimal("0.10"), "kg CO2e/t-km",
               "Nilai tipikal truk diesel muatan rata-rata (±0,1 kg CO2e/t-km). Ganti dengan faktor armada sendiri atau GLEC Framework", False),
    FactorSpec("waste_default", "Pengolahan limbah padat/B3", Decimal("0.65"), "t CO2e/t",
               "Asumsi awal insinerasi limbah B3. Ganti dengan faktor dari pengolah limbah berizin yang dipakai", False),
)


# ---------------------------------------------------------------------------------------------
# CBAM — barang Annex I, negara EU ETS, dan nilai bawaan prekursor (Reg. (EU) 2023/956)
# ---------------------------------------------------------------------------------------------
CBAM_SECTORS: dict[str, str] = {
    "semen": "Semen", "listrik": "Listrik", "pupuk": "Pupuk", "besi_baja": "Besi & baja",
    "aluminium": "Aluminium", "hidrogen": "Hidrogen",
}

# Kode CN Annex I Reg. 2023/956 (prefiks). Entri 8 digit berakhiran "00" adalah satu subpos HS 6 digit utuh, jadi ditulis
# 6 digit: kode HS 6 digit dan kode BTKI/AHTN 8 digit Indonesia (6 digit pertamanya = HS) ikut terklasifikasi benar.
# Satu-satunya pemecahan 8 digit sungguhan adalah 2507 00 80 (tanah liat kaolin lain), yang harus ditulis lengkap.
_ANNEX_I: tuple[tuple[str, str], ...] = (
    ("25070080", "semen"), ("252310", "semen"), ("252321", "semen"), ("252329", "semen"),
    ("252330", "semen"), ("252390", "semen"),
    ("271600", "listrik"),
    ("280800", "pupuk"), ("2814", "pupuk"), ("283421", "pupuk"), ("3102", "pupuk"), ("3105", "pupuk"),
    ("260112", "besi_baja"), ("72", "besi_baja"),
    *((c, "besi_baja") for c in ("7301", "7302", "7303", "7304", "7305", "7306", "7307", "7308", "7309", "7310",
                                 "7311", "7318", "7326")),
    *((c, "aluminium") for c in ("7601", "7603", "7604", "7605", "7606", "7607", "7608", "7609", "7610", "7611",
                                 "7612", "7613", "7614", "7616")),
    ("280410", "hidrogen"),
)
# pengecualian di dalam prefiks di atas: 3105 60; 7204 (skrap); 7202 kecuali ferro-mangan (72021), ferro-krom (72024),
# ferro-nikel (72026)
_ANNEX_I_EXCEPT = ("310560", "7204")
_FERRO_INCLUDED = ("72021", "72024", "72026")
KAOLIN_CN = "25070080"


def normalise_cn(code: str | None) -> str:
    """'7208 51 20' / '7208.51.20' / 'ex 2507 00 80' / 'HS 7306.30' → digit saja."""
    return re.sub(r"\D", "", code or "")


def annex_i_sector(code: str | None) -> tuple[str | None, str]:
    """Sektor CBAM untuk kode CN (atau HS 6 digit / BTKI 8 digit), atau (None, alasan).

    Mengikuti Annex I Reg. 2023/956. Hasil "ambigu" bila kode
    terlalu pendek untuk entri yang lebih rinci (mis. '2507 00' bisa kaolin atau bukan)."""
    cn = normalise_cn(code)
    if len(cn) < 4:
        return None, "Kode CN kosong atau kurang dari 4 digit"
    if any(cn.startswith(x) for x in _ANNEX_I_EXCEPT) or (cn.startswith("7202") and not cn.startswith(_FERRO_INCLUDED)
                                                          and len(cn) >= 5):
        return None, "Kode CN dikecualikan dari Annex I (skrap, ferro-alloy lain, atau 3105 60)"
    if cn == "7202":
        return None, "Kode CN 7202 kurang lengkap; hanya ferro-mangan, ferro-krom, dan ferro-nikel yang termasuk Annex I"
    for prefix, sector in _ANNEX_I:
        if cn.startswith(prefix):
            return sector, ""
        if len(cn) < len(prefix) and prefix.startswith(cn):
            return None, f"Kode CN {cn} kurang lengkap; tulis 8 digit untuk memastikan termasuk Annex I"
    return None, "Bukan barang Annex I CBAM"


# --- Deteksi sektor perusahaan dari kode CN produknya -----------------------------------------------------------
# Produk sawit (bukan barang Annex I → bagian CBAM bersifat sukarela). 1511 minyak sawit, 1513 21/29 minyak inti sawit,
# 1207 10 biji/inti sawit, 2306 60 bungkil inti sawit, 3823 asam lemak (PFAD) — hanya dipakai untuk mengenali perusahaan sawit.
PALM_CN = ("1511", "151321", "151329", "120710", "230660")
# Kategori yang hanya relevan untuk rantai kebun–pabrik sawit
SAWIT_ONLY_TYPES = ("lahan", "pupuk", "pome")
# Emisi tidak langsung masuk SEE barang hanya untuk semen dan pupuk (Pasal 7 jo. Annex IV, Reg. 2023/956)
INDIRECT_SECTORS = ("semen", "pupuk")
# Sektor yang biasanya punya emisi proses (kalsinasi, reduktor/elektroda, N2O, PFC)
PROCESS_SECTORS = ("semen", "pupuk", "besi_baja", "aluminium", "hidrogen")
# Gas selain CO2 yang dihitung CBAM, per sektor (Annex I Reg. 2023/956)
SECTOR_GASES = {"pupuk": ("N2O",), "aluminium": ("CF4", "C2F6")}


def product_sector(cn_code: str | None) -> str | None:
    """'sawit' | kode sektor CBAM | None (kode kosong / sektor lain)."""
    cn = normalise_cn(cn_code)
    if not cn:
        return None
    if cn.startswith(PALM_CN):
        return "sawit"
    return annex_i_sector(cn)[0]


def detect_sectors(products) -> dict:
    """Ringkasan sektor perusahaan dari produknya. `products` = iterable objek/dict dengan code, name, cn_code."""
    get = lambda p, k: (p.get(k) if isinstance(p, dict) else getattr(p, k, None))  # noqa: E731
    groups: dict[str, list[str]] = {}
    no_cn, other = [], []
    for p in products:
        label = f"{get(p, 'code') or ''} {get(p, 'name') or ''}".strip()
        cn = get(p, "cn_code")
        sec = product_sector(cn)
        if not normalise_cn(cn):
            no_cn.append(label)
        elif sec:
            groups.setdefault(sec, []).append(label)
        else:
            other.append(label)
    cbam = [s for s in CBAM_SECTORS if s in groups]
    sectors = [{"code": s, "name": CBAM_SECTORS[s], "count": len(groups[s]), "products": groups[s]} for s in cbam]
    palm = len(groups.get("sawit", []))
    known = sum(len(v) for v in groups.values()) + len(other)
    if cbam:
        summary = "Sektor CBAM: " + ", ".join(f"{x['name']} (dari {x['count']} produk)" for x in sectors)
    elif known:
        summary = "Produk bukan barang Annex I CBAM" + (" (produk sawit — pelaporan CBAM sukarela)" if palm else "")
    else:
        summary = "Kode CN produk belum diisi — sektor CBAM belum bisa dideteksi"
    return {
        "sectors": sectors, "primary": cbam[0] if cbam else None, "annex_i": bool(cbam),
        "palm_products": palm, "other_products": len(other), "missing_cn": no_cn,
        # perusahaan sawit: ada produk sawit, atau belum ada kode CN sama sekali (tidak mengubah perilaku lama)
        "is_palm": bool(palm) or not known,
        "indirect_counted": [s for s in cbam if s in INDIRECT_SECTORS],
        "summary": summary,
    }


def sector_mismatch(company_sector: str | None, detection: dict) -> str | None:
    """Peringatan bila sektor pilihan perusahaan tidak cocok dengan sektor hasil deteksi produk."""
    label = (company_sector or "").lower()
    if not label:
        return None
    says_palm = bool(re.search(r"sawit|palm|cpo", label))
    detected = {x["code"] for x in detection["sectors"]}
    if says_palm and detected and not detection["palm_products"]:
        names = ", ".join(x["name"] for x in detection["sectors"])
        return f"Sektor perusahaan '{company_sector}', tetapi kode CN produk menunjukkan sektor CBAM {names}."
    if not says_palm and detection["palm_products"] and not detected:
        return f"Sektor perusahaan '{company_sector}', tetapi semua produk berkode CN sawit."
    for code, name in CBAM_SECTORS.items():
        hit = code.replace("_", " ") in label or name.lower() in label or (code == "besi_baja" and re.search(r"besi|baja|steel", label))
        if hit and detected and code not in detected:
            names = ", ".join(x["name"] for x in detection["sectors"])
            return f"Sektor perusahaan '{company_sector}', tetapi kode CN produk terdeteksi sebagai {names}."
    return None


# Annex III titik 1 (negara/wilayah di luar UE yang dikecualikan karena EU ETS berlaku atau terhubung penuh) + 27 negara UE.
# Emisi prekursor dari negara-negara ini sudah dikenai EU ETS → tidak dihitung lagi (Annex IV titik 3, recital 18).
EU_ETS_COUNTRIES: dict[str, tuple[str, ...]] = {
    "AT": ("austria",), "BE": ("belgia", "belgium"), "BG": ("bulgaria",), "HR": ("kroasia", "croatia"),
    "CY": ("siprus", "cyprus"), "CZ": ("ceko", "republik ceko", "czechia", "czech republic"), "DK": ("denmark",),
    "EE": ("estonia",), "FI": ("finlandia", "finland"), "FR": ("prancis", "perancis", "france"),
    "DE": ("jerman", "germany"), "GR": ("yunani", "greece"), "HU": ("hungaria", "hungary"),
    "IE": ("irlandia", "ireland"), "IT": ("italia", "italy"), "LV": ("latvia",), "LT": ("lituania", "lithuania"),
    "LU": ("luksemburg", "luxembourg"), "MT": ("malta",), "NL": ("belanda", "netherlands"),
    "PL": ("polandia", "poland"), "PT": ("portugal",), "RO": ("rumania", "romania"), "SK": ("slowakia", "slovakia"),
    "SI": ("slovenia",), "ES": ("spanyol", "spain"), "SE": ("swedia", "sweden"),
    "IS": ("islandia", "iceland"), "LI": ("liechtenstein",), "NO": ("norwegia", "norway"),
    "CH": ("swiss", "switzerland", "swis"),
}
_ETS_NAMES = {n: iso for iso, names in EU_ETS_COUNTRIES.items() for n in names}


def ets_country(country: str | None) -> str | None:
    """Kode ISO negara EU ETS/terhubung bila `country` salah satunya, selain itu None."""
    c = (country or "").strip()
    if not c:
        return None
    if len(c) == 2 and c.upper() in EU_ETS_COUNTRIES:
        return c.upper()
    if c.upper() == "EL":
        return "GR"
    low = re.sub(r"\s+", " ", c.lower())
    if low in _ETS_NAMES:
        return _ETS_NAMES[low]
    return next((iso for n, iso in _ETS_NAMES.items() if re.search(rf"\b{re.escape(n)}\b", low)), None)


# Negara pengekspor umum di luar EU ETS → ISO 3166-1 alpha-2 (untuk nilai bawaan per negara asal, Annex IV titik 4.1)
OTHER_COUNTRIES: dict[str, tuple[str, ...]] = {
    "ID": ("indonesia",), "CN": ("china", "tiongkok", "cina", "rrt"), "IN": ("india",), "MY": ("malaysia",),
    "VN": ("vietnam", "viet nam"), "TH": ("thailand",), "KR": ("korea selatan", "south korea", "korea"),
    "JP": ("jepang", "japan"), "TR": ("turki", "turkey", "türkiye", "turkiye"), "RU": ("rusia", "russia"),
    "UA": ("ukraina", "ukraine"), "US": ("amerika serikat", "united states", "usa", "amerika"),
    "BR": ("brasil", "brazil"), "ZA": ("afrika selatan", "south africa"), "EG": ("mesir", "egypt"),
    "SA": ("arab saudi", "saudi arabia"), "AE": ("uni emirat arab", "united arab emirates", "uae"),
    "TW": ("taiwan",), "SG": ("singapura", "singapore"), "AU": ("australia",), "CA": ("kanada", "canada"),
    "MX": ("meksiko", "mexico"), "PH": ("filipina", "philippines"), "GB": ("inggris", "britania raya", "united kingdom", "uk"),
    "QA": ("qatar",), "OM": ("oman",), "BH": ("bahrain",), "IR": ("iran",), "PK": ("pakistan",), "BD": ("bangladesh",),
    "KZ": ("kazakhstan",), "RS": ("serbia",), "BA": ("bosnia", "bosnia dan herzegovina", "bosnia and herzegovina"),
    "ME": ("montenegro",), "MK": ("makedonia utara", "north macedonia"), "AL": ("albania",), "GE": ("georgia",),
    "MD": ("moldova",), "BY": ("belarus",), "AR": ("argentina",), "CL": ("chili", "chile"), "PE": ("peru",),
    "CO": ("kolombia", "colombia"), "DZ": ("aljazair", "algeria"), "MA": ("maroko", "morocco"), "TN": ("tunisia",),
    "NG": ("nigeria",), "MZ": ("mozambik", "mozambique"), "NZ": ("selandia baru", "new zealand"),
}
_ALL_NAMES = {**_ETS_NAMES, **{n: iso for iso, names in OTHER_COUNTRIES.items() for n in names}}


def country_iso(country: str | None) -> str | None:
    """Kode ISO 2 huruf dari kode atau nama negara (Indonesia/Inggris), atau None bila tidak dikenali."""
    c = (country or "").strip()
    if not c:
        return None
    if re.fullmatch(r"[A-Za-z]{2}", c):
        return "GR" if c.upper() == "EL" else c.upper()
    low = re.sub(r"\s+", " ", c.lower())
    if low in _ALL_NAMES:
        return _ALL_NAMES[low]
    # nama terpanjang dulu supaya "korea selatan" tidak kalah oleh "korea"
    for n in sorted(_ALL_NAMES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(n)}\b", low):
            return _ALL_NAMES[n]
    return None


def country_in_text(text: str) -> str | None:
    """Nama negara yang dikenal di dalam teks, juga bila OCR menempelkannya ke label ("Country of origindia").
    Nama terpanjang menang ("korea selatan" sebelum "korea"). Nama harus berakhir di batas kata ("perusahaan" bukan
    "Peru"); awalnya boleh menempel ke label hanya untuk nama > 3 huruf, nama pendek harus kata utuh."""
    low = (text or "").lower()
    for n in sorted(_ALL_NAMES, key=len, reverse=True):
        if re.search((rf"{re.escape(n)}\b" if len(n) > 3 else rf"\b{re.escape(n)}\b"), low):
            return n.title() if len(n) > 3 else n.upper()
    return None


PRECURSOR_SECTORS = ("besi_baja", "aluminium", "semen", "pupuk", "hidrogen")
MARKUP_CODE = "prec_def_markup"
PRECURSOR_PREFIX = "prec_def_"


def precursor_default_code(sector: str, kind: str, iso: str | None = None) -> str:
    """Kode faktor nilai bawaan prekursor: kind = dir | indir; `iso` = negara asal (nilai bawaan per negara)."""
    return f"prec_def_{sector}_{kind}" + (f"_{iso.upper()}" if iso else "")


def is_precursor_default(code: str) -> bool:
    return code.startswith(PRECURSOR_PREFIX)


# Nilai bawaan prekursor bernilai 0 dan berstatus draf sampai admin mengisinya dari Default Values Act.
# Faktor ini hanya wajib disetujui bila benar-benar dipakai (prekursor Annex I tanpa SEE pemasok).
PRECURSOR_DEFAULT_FACTORS: tuple[FactorSpec, ...] = (
    *(FactorSpec(precursor_default_code(s, k), f"Nilai bawaan prekursor {CBAM_SECTORS[s].lower()} — "
                 f"{'langsung' if k == 'dir' else 'tidak langsung'}", Decimal("0"), "t CO2e/t",
                 "Default Values Act CBAM (IR (EU) 2025/2621), tanpa mark-up; bila data negara asal tidak andal dipakai "
                 "rata-rata 10 negara pengekspor dengan intensitas tertinggi (Reg. 2023/956 Annex IV titik 4.1). "
                 "Ganti dengan nilai bawaan negara asal prekursor", False)
      for s in PRECURSOR_SECTORS for k in ("dir", "indir")),
    FactorSpec(MARKUP_CODE, "Mark-up nilai bawaan prekursor (0,10 = 10%)", Decimal("0"), "fraksi",
               "Mark-up proporsional di atas nilai bawaan (Reg. 2023/956 Annex IV titik 4.1). "
               "Ganti dengan mark-up tahun pelaporan dari Default Values Act", False),
)
ON_DEMAND_FACTORS = frozenset(f.code for f in PRECURSOR_DEFAULT_FACTORS)
DEFAULT_FACTORS = DEFAULT_FACTORS + PRECURSOR_DEFAULT_FACTORS

FACTOR_BY_CODE = {f.code: f for f in DEFAULT_FACTORS}

# Kategori dokumen yang memakai tiap faktor. Faktor yang semua kategorinya berstatus
# "Tidak berlaku" tidak dipakai perhitungan, sehingga tidak perlu disetujui untuk mengunci periode.
FACTOR_CATEGORIES: dict[str, tuple[str, ...]] = {
    "diesel_co2": ("bbm", "transport"),
    "gasoline_co2": ("bbm", "transport"),
    "fuel_oil_co2": ("bbm", "transport"),
    "lpg_co2": ("bbm", "transport"),
    "grid_ef": ("listrik",),
    "ef1_n2o": ("pupuk",),
    "urea_c": ("pupuk",),
    "pome_bo": ("pome",),
    "pome_mcf": ("pome",),
    "pome_m3_per_t_ffb": ("pome",),
    "pome_dcod_default": ("pome",),
    "biogas_ch4_fraction": ("pome",),
    "peat_co2": ("lahan",),
    "truck_tkm": ("transport",),
    "waste_default": ("b3",),
    **{code: ("material",) for code in ON_DEMAND_FACTORS},
}


def factor_in_use(code: str, excluded: set[str] | frozenset[str], needed: set[str] | frozenset[str] | None = None) -> bool:
    """Faktor ikut dipakai perhitungan. Faktor sesuai kebutuhan (nilai bawaan prekursor, termasuk yang per negara)
    hanya dipakai bila ada di `needed`."""
    if code in ON_DEMAND_FACTORS or is_precursor_default(code):
        return code in (needed or ()) and "material" not in excluded
    cats = FACTOR_CATEGORIES.get(code)
    return not cats or not all(c in excluded for c in cats)

GWP_SETS: dict[str, dict[str, Decimal]] = {
    # CF4/C2F6: PFC produksi aluminium primer (Annex I Reg. 2023/956) — IPCC AR5 WG1 Tabel 8.A.1, AR6 WG1 Tabel 7.SM.7
    "AR5": {"CH4": Decimal("28"), "N2O": Decimal("265"), "CF4": Decimal("6630"), "C2F6": Decimal("11100")},
    "AR6": {"CH4": Decimal("27.0"), "N2O": Decimal("273"), "CF4": Decimal("7380"), "C2F6": Decimal("12400")},
}

CH4_DENSITY_KG_M3 = Decimal("0.716")


def fossil_fraction(fuel_type: str) -> Decimal:
    """Fraksi fosil dari campuran biodiesel (B40 = 40% FAME → 60% fosil)."""
    t = (fuel_type or "").lower().replace(" ", "")
    m = re.search(r"b(\d{2})", t)
    if m:
        pct = int(m.group(1))
        if 0 < pct <= 100:
            return (Decimal(100 - pct) / Decimal(100)).quantize(Decimal("0.01"))
    if "biosolar" in t:
        return Decimal("0.60")  # asumsi mandatori B40 bila persen tidak tertulis
    return Decimal("1.00")


def fuel_factor_code(fuel_type: str) -> str:
    """Faktor CO2 per liter menurut jenis BBM. Solar/biosolar/HSD/dexlite/IDO memakai faktor solar."""
    t = (fuel_type or "").lower()
    if any(k in t for k in ("bensin", "pertalite", "pertamax", "gasoline")):
        return "gasoline_co2"
    if re.search(r"\bmfo\b|marine\s*fuel\s*oil|fuel\s*oil|minyak\s*bakar|residu", t):
        return "fuel_oil_co2"
    if re.search(r"\blpg\b|elpiji", t):
        return "lpg_co2"
    return "diesel_co2"
