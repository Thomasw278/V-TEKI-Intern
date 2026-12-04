"""Mesin hitung emisi tertanam (SEE) — murni Python, memakai Decimal.

Pola semua komponen: data aktivitas × faktor emisi × GWP.
Hasil dijumlahkan per kelompok (langsung / tidak langsung / hulu),
dialokasikan ke produk, lalu dibagi tonase produk.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from .catalog import (
    CBAM_SECTORS, GWP_SETS, KAOLIN_CN, MARKUP_CODE, annex_i_sector, country_iso, ets_country, fossil_fraction,
    fuel_factor_code, normalise_cn, precursor_default_code,
)

D0 = Decimal("0")
THOUSAND = Decimal("1000")


def d(x) -> Decimal:
    if isinstance(x, Decimal):
        return x
    if x is None or x == "":
        return D0
    return Decimal(str(x))


def fmt_id(x: Decimal, places: int = 0) -> str:
    """Format angka gaya Indonesia: 1.533.400 dan 0,938."""
    q = Decimal(1).scaleb(-places) if places else Decimal(1)
    v = x.quantize(q, rounding=ROUND_HALF_UP)
    s = f"{v:,.{places}f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


@dataclass
class FuelEntry:
    fuel_type: str
    volume_l: Decimal
    # alat bergerak (truk, kendaraan, alat berat) atau sumber di kebun berada di luar batas instalasi CBAM
    mobile: bool = False


@dataclass
class WasteEntry:
    mass_t: Decimal
    treatment: str = ""


@dataclass
class MaterialEntry:
    name: str
    quantity_t: Decimal
    see: Decimal  # t CO2e per t material (total; dipakai jejak karbon produk)
    cn_code: str = ""
    country: str = ""
    # SEE pemasok terpisah (Methodology Act Eq. 57–58); None = tidak diisi
    see_dir: Decimal | None = None
    see_indir: Decimal | None = None


@dataclass
class ProductInput:
    code: str
    name: str
    tonnes: Decimal
    price: Decimal = Decimal("1")


@dataclass
class ActivityData:
    fuels: list[FuelEntry] = field(default_factory=list)
    electricity_purchased_mwh: Decimal = D0
    electricity_sold_mwh: Decimal = D0
    n_applied_t: Decimal = D0
    urea_t: Decimal = D0
    pome_volume_m3: Decimal = D0
    pome_delta_cod_kg_m3: Decimal = D0
    pome_ch4_captured_t: Decimal = D0
    peat_area_ha: Decimal = D0
    wastes: list[WasteEntry] = field(default_factory=list)
    transport_tkm: Decimal = D0
    materials: list[MaterialEntry] = field(default_factory=list)
    products: list[ProductInput] = field(default_factory=list)
    ffb_processed_t: Decimal = D0  # info untuk validasi (rendemen, rasio POME)
    # kategori yang memakai nilai bawaan: {"pome": "alasan"}
    defaults_used: dict[str, str] = field(default_factory=dict)
    # kategori berstatus "Tidak berlaku" untuk perusahaan ini: {"pupuk": "alasan"}.
    # Datanya tidak dihitung dan baris rumusnya dilewati (bukan diisi 0 diam-diam).
    excluded: dict[str, str] = field(default_factory=dict)
    trace: list[dict] = field(default_factory=list)
    # data CBAM periode: {"verification": {...}, "carbon_price": {...}} (Pasal 8, 9, 10(5) Reg. 2025/2083)
    cbam_info: dict = field(default_factory=dict)


@dataclass
class Line:
    key: str
    name: str
    group: str  # direct | indirect | upstream
    scope: str
    activity: str
    factor: str
    formula: str
    calc: str
    value_t: Decimal
    source: str  # document | default


@dataclass
class Allocation:
    code: str
    name: str
    tonnes: Decimal
    price: Decimal
    share: Decimal
    see_direct: Decimal
    see_indirect: Decimal

    @property
    def see_total(self) -> Decimal:
        return self.see_direct + self.see_indirect


@dataclass
class Result:
    gwp_set: str
    allocation_method: str
    lines: list[Line]
    direct_t: Decimal
    indirect_t: Decimal
    upstream_t: Decimal
    electricity_sold_mwh: Decimal
    allocations: list[Allocation]
    biogenic_co2_t: Decimal
    excluded: dict[str, str] = field(default_factory=dict)
    cbam: dict | None = None

    @property
    def total_t(self) -> Decimal:
        return self.direct_t + self.indirect_t + self.upstream_t

    def to_dict(self) -> dict:
        r6 = lambda v: float(v.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
        return {
            "gwp_set": self.gwp_set,
            "allocation_method": self.allocation_method,
            "direct_t": r6(self.direct_t),
            "indirect_t": r6(self.indirect_t),
            "upstream_t": r6(self.upstream_t),
            "total_t": r6(self.total_t),
            "biogenic_co2_t": r6(self.biogenic_co2_t),
            "electricity_sold_mwh": r6(self.electricity_sold_mwh),
            "excluded": [{"code": k, "reason": v} for k, v in self.excluded.items()],
            "lines": [
                {
                    "key": ln.key, "name": ln.name, "group": ln.group, "scope": ln.scope,
                    "activity": ln.activity, "factor": ln.factor, "formula": ln.formula,
                    "calc": ln.calc, "value_t": r6(ln.value_t), "source": ln.source,
                }
                for ln in self.lines
            ],
            "allocations": [
                {
                    "code": a.code, "name": a.name, "tonnes": r6(a.tonnes), "price": r6(a.price),
                    "share": r6(a.share), "see_direct": r6(a.see_direct),
                    "see_indirect": r6(a.see_indirect), "see_total": r6(a.see_total),
                }
                for a in self.allocations
            ],
            "cbam": self.cbam,
        }


class CalculationError(ValueError):
    pass


def calculate(
    act: ActivityData,
    factors: dict[str, Decimal],
    gwp_set: str = "AR5",
    allocation: str = "economic",
) -> Result:
    if gwp_set not in GWP_SETS:
        raise CalculationError(f"Set GWP tidak dikenal: {gwp_set}")
    if allocation not in ("economic", "mass"):
        raise CalculationError(f"Metode alokasi tidak dikenal: {allocation}")
    gwp = GWP_SETS[gwp_set]
    f = {k: d(v) for k, v in factors.items()}

    def need(code: str) -> Decimal:
        if code not in f:
            raise CalculationError(f"Faktor emisi '{code}' belum tersedia")
        return f[code]

    lines: list[Line] = []
    src = lambda cat: "default" if cat in act.defaults_used else "document"
    # Kategori "Tidak berlaku" dilewati seluruhnya: barisnya tidak dibuat dan faktornya tidak diminta.
    skip = lambda cat: cat in act.excluded  # noqa: E731

    # 1. BBM (Scope 1): volume × fraksi fosil × EF; bagian bio dicatat terpisah.
    # BBM dari dokumen transportasi ikut di baris ini, jadi baris tetap ada selama masih ada volume.
    bio_t = D0
    if not (skip("bbm") and not act.fuels):
        fuel_t = D0
        total_l = D0
        parts = []
        for fe in act.fuels:
            frac = fossil_fraction(fe.fuel_type)
            ef = need(fuel_factor_code(fe.fuel_type))
            fuel_t += fe.volume_l * frac * ef / THOUSAND
            bio_t += fe.volume_l * (Decimal(1) - frac) * ef / THOUSAND
            total_l += fe.volume_l
            parts.append(f"{fmt_id(fe.volume_l)} L × {fmt_id(frac, 2)} × {fmt_id(ef, 2)}")
        lines.append(Line(
            "bbm", "BBM fosil", "direct", "Scope 1",
            f"{fmt_id(total_l)} L", "EF per jenis BBM × fraksi fosil",
            "E = Σ volume × fraksi fosil × EF ÷ 1000",
            (" + ".join(parts) or "0") + " ÷ 1000", fuel_t, src("bbm"),
        ))

    # 2. Listrik dibeli (Scope 2)
    if not skip("listrik"):
        grid = need("grid_ef")
        elec_t = act.electricity_purchased_mwh * grid
        lines.append(Line(
            "listrik", "Listrik dibeli", "indirect", "Scope 2",
            f"{fmt_id(act.electricity_purchased_mwh, 1)} MWh", f"{fmt_id(grid, 3)} t CO2/MWh",
            "E = MWh dibeli × EF jaringan",
            f"{fmt_id(act.electricity_purchased_mwh, 1)} × {fmt_id(grid, 3)}", elec_t, src("listrik"),
        ))

    if not skip("pupuk"):
        # 3. Pupuk N2O
        ef1 = need("ef1_n2o")
        n2o_t = act.n_applied_t * ef1 * Decimal(44) / Decimal(28) * gwp["N2O"]
        lines.append(Line(
            "pupuk_n2o", "Pupuk — N2O", "direct", "Scope 1",
            f"{fmt_id(act.n_applied_t, 1)} t N", f"EF1 {fmt_id(ef1, 3)} · GWP {fmt_id(gwp['N2O'])}",
            "E = N × EF1 × 44/28 × GWP N2O",
            f"{fmt_id(act.n_applied_t, 1)} × {fmt_id(ef1, 3)} × 44/28 × {fmt_id(gwp['N2O'])}", n2o_t, src("pupuk"),
        ))

        # 4. Urea CO2
        uc = need("urea_c")
        urea_t = act.urea_t * uc * Decimal(44) / Decimal(12)
        lines.append(Line(
            "pupuk_urea", "Pupuk — urea CO2", "direct", "Scope 1",
            f"{fmt_id(act.urea_t, 1)} t urea", f"{fmt_id(uc, 2)} t C/t",
            "E = massa urea × 0,20 × 44/12",
            f"{fmt_id(act.urea_t, 1)} × {fmt_id(uc, 2)} × 44/12", urea_t, src("pupuk"),
        ))

    # 5. POME CH4
    if not skip("pome"):
        bo, mcf = need("pome_bo"), need("pome_mcf")
        cod_kg = act.pome_volume_m3 * act.pome_delta_cod_kg_m3
        ch4_t = cod_kg * bo * mcf / THOUSAND - act.pome_ch4_captured_t
        if ch4_t < 0:
            ch4_t = D0
        pome_t = ch4_t * gwp["CH4"]
        lines.append(Line(
            "pome", "Limbah cair (POME) — CH4", "direct", "Scope 1",
            f"{fmt_id(act.pome_volume_m3)} m3 · ΔCOD {fmt_id(act.pome_delta_cod_kg_m3, 1)} kg/m3",
            f"Bo {fmt_id(bo, 2)} · MCF {fmt_id(mcf, 2)} · GWP {fmt_id(gwp['CH4'])}",
            "E = (volume × ΔCOD × Bo × MCF ÷ 1000 − CH4 tertangkap) × GWP CH4",
            f"({fmt_id(act.pome_volume_m3)} × {fmt_id(act.pome_delta_cod_kg_m3, 1)} × {fmt_id(bo, 2)} × {fmt_id(mcf, 2)} ÷ 1000 − {fmt_id(act.pome_ch4_captured_t, 1)}) × {fmt_id(gwp['CH4'])}",
            pome_t, src("pome"),
        ))

    # 6. Lahan gambut
    if not skip("lahan"):
        # faktor yang hilang tidak boleh diam-diam menjadi nol bila kegiatannya ada
        peat_ef = need("peat_co2") if act.peat_area_ha > 0 else f.get("peat_co2", D0)
        peat_t = act.peat_area_ha * peat_ef
        lines.append(Line(
            "lahan", "Lahan gambut", "direct", "Scope 1",
            f"{fmt_id(act.peat_area_ha, 1)} ha gambut", f"{fmt_id(peat_ef, 1)} t CO2/ha",
            "E = luas gambut × EF gambut",
            f"{fmt_id(act.peat_area_ha, 1)} × {fmt_id(peat_ef, 1)}", peat_t, src("lahan"),
        ))

    # 7. Limbah padat & B3
    if not skip("b3"):
        waste_mass = sum((w.mass_t for w in act.wastes), D0)
        wef = need("waste_default") if waste_mass > 0 else f.get("waste_default", D0)
        waste_t = waste_mass * wef
        lines.append(Line(
            "b3", "Limbah padat & B3", "direct", "Scope 1/3",
            f"{fmt_id(waste_mass, 1)} t", f"{fmt_id(wef, 2)} t CO2e/t",
            "E = massa × EF metode olah",
            f"{fmt_id(waste_mass, 1)} × {fmt_id(wef, 2)}", waste_t, src("b3"),
        ))

    # 8. Transportasi (hulu)
    if not skip("transport"):
        tef = need("truck_tkm") if act.transport_tkm > 0 else f.get("truck_tkm", D0)
        trans_t = act.transport_tkm * tef / THOUSAND
        lines.append(Line(
            "transport", "Transportasi", "upstream", "Hulu",
            f"{fmt_id(act.transport_tkm)} t-km", f"{fmt_id(tef, 2)} kg/t-km",
            "E = muatan × jarak × EF moda ÷ 1000",
            f"{fmt_id(act.transport_tkm)} × {fmt_id(tef, 2)} ÷ 1000", trans_t, src("transport"),
        ))

    # 9. Material prekursor (hulu)
    if not skip("material"):
        mat_t = sum((m.quantity_t * m.see for m in act.materials), D0)
        lines.append(Line(
            "material", "Material prekursor", "upstream", "Hulu",
            f"{len(act.materials)} baris material", "SEE pemasok",
            "E = Σ massa material × SEE material",
            " + ".join(f"{fmt_id(m.quantity_t, 1)} × {fmt_id(m.see, 3)}" for m in act.materials) or "0",
            mat_t, src("material"),
        ))

    direct = sum((ln.value_t for ln in lines if ln.group == "direct"), D0)
    indirect = sum((ln.value_t for ln in lines if ln.group == "indirect"), D0)
    upstream = sum((ln.value_t for ln in lines if ln.group == "upstream"), D0)

    # Alokasi ke produk
    products = [p for p in act.products if p.tonnes > 0]
    if not products:
        raise CalculationError("Tonase produk belum ada — unggah dokumen produksi terlebih dulu")
    weight = lambda p: p.tonnes * (p.price if allocation == "economic" else Decimal(1))
    denom = sum((weight(p) for p in products), D0)
    if denom <= 0:
        raise CalculationError("Harga produk wajib diisi untuk alokasi ekonomi")
    allocs = []
    for p in products:
        share = weight(p) / denom
        allocs.append(Allocation(
            p.code, p.name, p.tonnes, p.price, share,
            (direct + upstream) * share / p.tonnes,
            indirect * share / p.tonnes,
        ))

    res = Result(gwp_set, allocation, lines, direct, indirect, upstream,
                 act.electricity_sold_mwh, allocs, bio_t, dict(act.excluded))
    res.cbam = cbam_boundary(act, f, lines, products)
    return res




# ---------------------------------------------------------------------------------------------
# Batas CBAM — Reg. (EU) 2023/956 sebagaimana diubah Reg. (EU) 2025/2083; Methodology Act Annex II & III
# ---------------------------------------------------------------------------------------------
# Perhitungan di atas adalah jejak karbon produk (kebun → pabrik). CBAM lebih sempit:
#   SEE_g       = (AttrEm_g + EE_InpMat) / AL_g                     (Annex IV titik 3, diganti Reg. 2025/2083)
#   SEE_g,dir   = (AttrEm_dir + Σ M_i · SEE_i,dir) / AL_g          (Eq. 57/59/60)
#   SEE_g,indir = (AttrEm_indir + Σ M_i · SEE_i,indir) / AL_g      (Eq. 58)
#   AttrEm_indir = Em_el,cons = E_el · EF_el                         (Eq. 56 & 35)
#   Em (bahan bakar) = AD · EF · OF, AD = FQ · NCV                  (Eq. 5 & 6)
# Aturan batas yang diterapkan:
#   • hanya instalasi, diselaraskan dengan EU ETS (Pasal 7(7)(a)); kebun, transportasi, alat bergerak tidak termasuk
#   • gas: CO2 untuk semua sektor; N2O hanya produksi pupuk; PFC hanya aluminium → CH4 tidak dihitung
#   • prekursor: hanya barang Annex I yang berasal dari negara di luar EU ETS (Annex IV titik 3, recital 18);
#     tanpa SEE pemasok → nilai bawaan + mark-up (Annex IV titik 4.1)
#   • biomassa (fraksi FAME biosolar) dihitung seperti fosil kecuali memenuhi kriteria RED II
#   • produk bersama dari satu proses dibagi menurut unit fungsional (ton), bukan nilai ekonomi
#   • total dibulatkan ke ton utuh, SEE maksimal 5 desimal

CBAM_OUTSIDE = {
    "pome": "CH₄ tidak termasuk gas rumah kaca CBAM (hanya CO₂, N₂O pupuk, PFC aluminium)",
    "pupuk_n2o": "Emisi lapangan kebun, di luar batas instalasi; N₂O CBAM hanya untuk produksi pupuk",
    "pupuk_urea": "Aplikasi urea di kebun, di luar batas instalasi",
    "lahan": "Emisi lahan/gambut tidak termasuk cakupan CBAM",
    "b3": "Pengolahan limbah di luar instalasi tidak termasuk batas CBAM",
    "transport": "Transportasi antarlokasi tidak termasuk batas CBAM",
}

BASIS = "Reg. (EU) 2023/956 diubah Reg. (EU) 2025/2083 · Annex IV titik 3 & 4.1 · Methodology Act Annex III"


def _r5(x: Decimal) -> float:
    return float(x.quantize(Decimal("0.00001"), rounding=ROUND_HALF_UP))


def _r2(x: Decimal) -> float:
    return float(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _calcined(name: str) -> bool:
    return bool(re.search(r"kalsin|calcin|metakaolin", name or "", re.I))


def _rounded_totals(attr_dir: Decimal, attr_indir: Decimal, prec_dir: Decimal, prec_indir: Decimal) -> dict:
    """Total dilaporkan dalam ton utuh. Setiap total disusun dari komponen yang sudah dibulatkan, sehingga
    angka di XML/XLSX/pernyataan selalu bisa dijumlahkan (AttrEm + prekursor = emisi tertanam; dir + indir = total).
    SEE tetap dihitung dari angka yang belum dibulatkan (maksimal 5 desimal)."""
    rnd = lambda x: int(x.quantize(Decimal(1), rounding=ROUND_HALF_UP))  # noqa: E731
    a_dir, a_indir, p_dir, p_indir = rnd(attr_dir), rnd(attr_indir), rnd(prec_dir), rnd(prec_indir)
    return {
        "attr_dir_t": a_dir, "attr_indir_t": a_indir,
        "precursor_dir_t": p_dir, "precursor_indir_t": p_indir, "precursor_t": p_dir + p_indir,
        "embedded_dir_t": a_dir + p_dir, "embedded_indir_t": a_indir + p_indir,
        "embedded_total_t": a_dir + p_dir + a_indir + p_indir,
    }


def precursor_plan(materials: list[MaterialEntry], f: dict[str, Decimal] | None = None) -> tuple[list[dict], set[str]]:
    """Status tiap material terhadap EE_InpMat CBAM + kode faktor nilai bawaan yang dibutuhkan.

    status: counted (prekursor Annex I, dihitung) · unclassified (kode CN kosong, dihitung konservatif bila ada SEE)
            · excluded (bukan Annex I / asal EU ETS / kaolin tidak dikalsinasi / listrik).
    method: supplier (SEE langsung & tidak langsung dari pemasok) · supplier_total (hanya SEE total → langsung)
            · default (nilai bawaan × (1 + mark-up)) · none.
    """
    f = f or {}
    rows: list[dict] = []
    needed: set[str] = set()
    markup = d(f.get(MARKUP_CODE))
    for m in materials:
        cn = normalise_cn(m.cn_code)
        sector, why = annex_i_sector(cn) if cn else (None, "")
        row = {"name": m.name, "cn_code": cn, "sector": sector, "sector_name": CBAM_SECTORS.get(sector or "", ""),
               "country": m.country or "", "quantity_t": float(m.quantity_t), "status": "counted", "method": "none",
               "see_dir": 0.0, "see_indir": 0.0, "emb_dir_t": 0.0, "emb_indir_t": 0.0, "reason": "", "notes": []}
        supplier_split = m.see_dir is not None or m.see_indir is not None
        see_dir, see_indir = D0, D0
        if not cn:
            row["status"] = "unclassified"
            row["reason"] = "Kode CN kosong: belum bisa dipastikan termasuk Annex I. Dihitung konservatif dengan SEE pemasok."
        elif sector is None:
            row["status"], row["reason"] = "excluded", why
        elif sector == "listrik":
            row["status"], row["reason"] = "excluded", "Listrik dihitung sebagai emisi tidak langsung (E_el × EF_el), bukan prekursor"
        elif cn.startswith(KAOLIN_CN) and not _calcined(m.name):
            row["status"] = "excluded"
            row["reason"] = ("Tanah liat kaolin yang tidak dikalsinasi dikeluarkan dari Annex I (Reg. 2025/2083 Pasal 1 "
                             "titik 28). Tulis 'kalsinasi' di nama material bila memang dikalsinasi.")
        elif iso := ets_country(m.country):
            row["status"] = "excluded"
            row["reason"] = (f"Berasal dari {iso} (EU ETS atau terhubung penuh): emisinya sudah dikenai EU ETS dan tidak "
                             "dihitung lagi (Annex IV titik 3, recital 18)")
        if row["status"] == "excluded":
            # nilai pembanding (jika SEE pemasok diketahui) supaya terlihat berapa yang dikeluarkan
            ref = (d(m.see_dir) + d(m.see_indir)) if supplier_split else m.see
            row["emb_dir_t"] = float(m.quantity_t * ref)
            rows.append(row)
            continue
        if row["status"] == "counted" and not (m.country or "").strip():
            row["notes"].append("Negara asal kosong: dianggap di luar EU ETS (konservatif)")
        if supplier_split:
            see_dir, see_indir = d(m.see_dir), d(m.see_indir)
            row["method"] = "supplier"
        elif m.see > 0:
            see_dir = m.see
            row["method"] = "supplier_total"
            row["notes"].append("SEE pemasok tidak dipisah langsung/tidak langsung; seluruhnya dicatat sebagai langsung")
        elif row["status"] == "counted":
            # Annex IV titik 4.1: nilai bawaan negara pengekspor bila tersedia; selain itu nilai bawaan sektor
            # (rata-rata 10 negara pengekspor dengan intensitas tertinggi bila data negara asal tidak andal)
            iso = country_iso(m.country)
            cd, ci = precursor_default_code(sector, "dir", iso), precursor_default_code(sector, "indir", iso)
            if not iso or (cd not in f and ci not in f):
                cd, ci = precursor_default_code(sector, "dir"), precursor_default_code(sector, "indir")
                row["default_basis"] = "sector"
            else:
                row["default_basis"] = f"country:{iso}"
            needed.update((cd, ci, MARKUP_CODE))
            see_dir = d(f.get(cd)) * (Decimal(1) + markup)
            see_indir = d(f.get(ci)) * (Decimal(1) + markup)
            row["method"] = "default"
            row["markup"] = float(markup)
            row["default_codes"] = [cd, ci]
            if row["default_basis"] == "sector" and iso:
                row["notes"].append(f"Nilai bawaan negara {iso} belum ada; memakai nilai bawaan sektor")
            if see_dir + see_indir <= 0:
                row["notes"].append("Nilai bawaan sektor ini belum diisi di halaman Faktor emisi")
        else:
            row["notes"].append("Tanpa SEE pemasok dan tanpa kode CN: dihitung nol sampai salah satunya diisi")
        row["see_dir"], row["see_indir"] = _r5(see_dir), _r5(see_indir)
        row["emb_dir_t"] = float(m.quantity_t * see_dir)
        row["emb_indir_t"] = float(m.quantity_t * see_indir)
        rows.append(row)
    return rows, needed


def needed_default_factors(act: ActivityData, f: dict[str, Decimal] | None = None) -> set[str]:
    """Faktor nilai bawaan prekursor yang benar-benar dipakai periode ini (wajib disetujui sebelum dikunci).
    `f` diperlukan untuk tahu apakah faktor per negara asal tersedia."""
    if "material" in act.excluded:
        return set()
    return precursor_plan(act.materials, f)[1]


def carbon_price_summary(cp: dict | None, embedded_t: Decimal) -> dict:
    """Harga karbon yang dibayar efektif di negara ketiga (Pasal 9 & 10(5)(d)).

    Tiap baris: (harga − rabat) per t CO2e dalam mata uang lokal ÷ kurs rata-rata tahunan (mata uang lokal per EUR)
    × emisi yang dikenai. Konversi ke jumlah sertifikat dilakukan deklaran (implementing act Pasal 9(5))."""
    status = (cp or {}).get("status")
    base = {"status": "unset", "entries": [], "paid_eur_total": 0.0, "covered_t": 0.0, "effective_eur_per_t": 0.0,
            "warnings": []}
    if status == "none":
        return {**base, "status": "none",
                "note": "Tidak ada harga karbon yang dibayar efektif di negara ketiga untuk emisi ini (dinyatakan nol)."}
    if status != "paid":
        return {**base, "note": "Harga karbon belum dinyatakan untuk periode ini."}
    entries, paid, covered, warns = [], D0, D0, []
    for e in cp.get("entries") or []:
        price, rebate, cov = d(e.get("price_per_t")), d(e.get("rebate_per_t")), d(e.get("covered_t"))
        cur = (e.get("currency") or "EUR").upper()
        fx = Decimal(1) if cur == "EUR" else d(e.get("fx_per_eur"))
        if fx <= 0:
            warns.append(f"Kurs {cur}/EUR belum diisi untuk {e.get('instrument') or 'harga karbon'}; baris tidak dihitung")
            fx = None
        eff = max(price - rebate, D0) / fx if fx else D0
        entries.append({**e, "currency": cur, "effective_eur_per_t": _r2(eff), "paid_eur": _r2(eff * cov)})
        paid += eff * cov
        covered += cov
    if covered > embedded_t > 0:
        warns.append("Emisi yang dikenai harga karbon melebihi emisi tertanam batas CBAM; periksa kembali angkanya")
    return {**base, "status": "paid", "entries": entries, "paid_eur_total": _r2(paid), "covered_t": float(covered),
            "effective_eur_per_t": _r2(paid / covered) if covered > 0 else 0.0, "warnings": warns,
            "note": "Harga karbon dibayar efektif setelah dikurangi rabat/kompensasi (Pasal 9(1))."}


def verification_summary(v: dict | None) -> dict:
    """Status verifikasi data aktual (Pasal 8(1)). Lengkap = nama verifikator + nomor akreditasi + tanggal laporan."""
    v = v or {}
    fields = {k: (v.get(k) or "") for k in ("verifier_name", "accreditation_id", "report_date", "report_ref")}
    complete = all(fields[k] for k in ("verifier_name", "accreditation_id", "report_date"))
    verified = v.get("status") == "verified" and complete
    return {"status": "verified" if verified else "unverified", **fields, "verified": verified}


def cbam_boundary(act: ActivityData, f: dict[str, Decimal], lines: list[Line], products: list[ProductInput]) -> dict:
    """Emisi tertanam menurut batas CBAM, dilaporkan berdampingan dengan jejak karbon produk."""
    out: list[dict] = []
    calc_lines: list[dict] = []
    warnings: list[str] = []

    def ef_of(fuel_type: str) -> Decimal:
        # faktor yang hilang tidak boleh diam-diam menjadi nol (emisi CBAM terlalu rendah)
        code = fuel_factor_code(fuel_type)
        if code not in f:
            raise CalculationError(f"Faktor emisi '{code}' belum tersedia untuk {fuel_type}")
        return f[code]

    # DirEm*: pembakaran bahan bakar di sumber stasioner (genset, boiler) — Eq. 5: AD × EF × OF (OF = 1)
    stat = [fe for fe in act.fuels if not fe.mobile]
    mob = [fe for fe in act.fuels if fe.mobile]
    dir_em = D0
    parts = []
    for fe in stat:
        ef = ef_of(fe.fuel_type)
        dir_em += fe.volume_l * ef / THOUSAND  # seluruh volume: fraksi bio belum dibuktikan memenuhi RED II
        parts.append(f"{fmt_id(fe.volume_l)} L × {fmt_id(ef, 2)}")
    if stat or "bbm" not in act.excluded:
        calc_lines.append({
            "key": "dir_fuel", "name": "Pembakaran bahan bakar stasioner (DirEm*)", "kind": "direct",
            "formula": "Em = AD × EF × OF; AD = FQ × NCV (Eq. 5–6), EF per liter = NCV × EF × ρ, OF = 1",
            "calc": (" + ".join(parts) or "0") + " ÷ 1000", "value_t": float(dir_em),
        })
    mob_t = sum((fe.volume_l * fossil_fraction(fe.fuel_type) * ef_of(fe.fuel_type) / THOUSAND for fe in mob), D0)
    if mob:
        out.append({"key": "bbm_mobile", "name": "BBM alat bergerak, kendaraan & sumber di kebun", "value_t": float(mob_t),
                    "reason": "Alat bergerak dan sumber di luar pabrik (kebun) tidak termasuk batas sistem instalasi CBAM"})
    bio_stat = sum((fe.volume_l * (Decimal(1) - fossil_fraction(fe.fuel_type)) * ef_of(fe.fuel_type) / THOUSAND for fe in stat), D0)

    # AttrEm_indir = E_el × EF_el (Eq. 56 & 35)
    indir = D0
    if "listrik" not in act.excluded:
        grid = f.get("grid_ef")
        if grid is None and act.electricity_purchased_mwh > 0:
            raise CalculationError("Faktor emisi 'grid_ef' belum tersedia untuk listrik yang dikonsumsi")
        grid = d(grid)
        indir = act.electricity_purchased_mwh * grid
        calc_lines.append({
            "key": "indir_el", "name": "Listrik yang dikonsumsi (Em_el,cons)", "kind": "indirect",
            "formula": "AttrEm_indir = E_el × EF_el (Eq. 56 & 35)",
            "calc": f"{fmt_id(act.electricity_purchased_mwh, 1)} MWh × {fmt_id(grid, 3)}", "value_t": float(indir),
        })

    # EE_InpMat = Σ M_i × SEE_i — hanya prekursor Annex I dari negara di luar EU ETS (Annex IV titik 3, diganti 2025/2083)
    plan: list[dict] = []
    prec_dir, prec_indir = D0, D0
    if "material" not in act.excluded and act.materials:
        plan, _ = precursor_plan(act.materials, f)
        inside = [p for p in plan if p["status"] != "excluded"]
        prec_dir = sum((d(p["emb_dir_t"]) for p in inside), D0)
        prec_indir = sum((d(p["emb_indir_t"]) for p in inside), D0)
        calc_lines.append({
            "key": "prec_dir", "name": "Prekursor — langsung (EE_InpMat,dir)", "kind": "precursor",
            "formula": "Σ M_i × SEE_i,dir (Eq. 60) · hanya barang Annex I asal non-EU ETS",
            "calc": " + ".join(f"{fmt_id(d(p['quantity_t']), 1)} × {fmt_id(d(p['see_dir']), 3)}" for p in inside) or "0",
            "value_t": float(prec_dir),
        })
        calc_lines.append({
            "key": "prec_indir", "name": "Prekursor — tidak langsung (EE_InpMat,indir)", "kind": "precursor",
            "formula": "Σ M_i × SEE_i,indir (Eq. 58 & 60)",
            "calc": " + ".join(f"{fmt_id(d(p['quantity_t']), 1)} × {fmt_id(d(p['see_indir']), 3)}" for p in inside) or "0",
            "value_t": float(prec_indir),
        })
        for i, p in enumerate(plan):
            if p["status"] == "excluded":
                out.append({"key": f"prec_out_{i}", "name": f"Material: {p['name']}", "value_t": p["emb_dir_t"],
                            "reason": p["reason"]})
        if any(p["method"] == "default" and p["see_dir"] + p["see_indir"] <= 0 for p in plan):
            warnings.append("Ada prekursor Annex I tanpa SEE pemasok yang nilai bawaannya belum diisi, sehingga masih "
                            "dihitung nol. Isi nilai bawaan sektor dan mark-up di halaman Faktor emisi.")
        no_cn = [p for p in plan if p["status"] == "unclassified"]
        if no_cn:
            warnings.append(f"{len(no_cn)} material tanpa kode CN dihitung konservatif sebagai prekursor. Isi kode CN supaya "
                            "material yang bukan barang Annex I dikeluarkan dari EE_InpMat.")
        if any(p["status"] == "unclassified" and p["method"] == "none" for p in plan):
            warnings.append("Material tanpa kode CN dan tanpa SEE pemasok masih dihitung nol.")

    for ln in lines:
        if ln.key in CBAM_OUTSIDE and ln.value_t > 0:
            out.append({"key": ln.key, "name": ln.name, "value_t": float(ln.value_t), "reason": CBAM_OUTSIDE[ln.key]})

    attr_dir = dir_em
    ee_dir = attr_dir + prec_dir
    ee_indir = indir + prec_indir
    ee_total = ee_dir + ee_indir

    info = act.cbam_info or {}
    cp = carbon_price_summary(info.get("carbon_price"), ee_total)
    warnings += cp["warnings"]
    ver = verification_summary(info.get("verification"))
    paid_total = d(cp["paid_eur_total"])

    al = sum((p.tonnes for p in products), D0)
    allocs = []
    for p in products:
        share = p.tonnes / al if al > 0 else D0  # unit fungsional = ton produk (Annex III A.2)
        allocs.append({"code": p.code, "name": p.name, "tonnes": float(p.tonnes), "share": _r5(share),
                       "see_dir": _r5(ee_dir * share / p.tonnes), "see_indir": _r5(ee_indir * share / p.tonnes),
                       "see_total": _r5(ee_total * share / p.tonnes),
                       "carbon_price_eur_per_t": _r2(paid_total * share / p.tonnes)})

    methods = {m: sum(1 for p in plan if p["method"] == m) for m in ("supplier", "supplier_total", "default")}
    return {
        "basis": BASIS,
        **_rounded_totals(attr_dir, indir, prec_dir, prec_indir),
        "activity_level_t": float(al), "biomass_not_zero_rated_t": float(bio_stat),
        "lines": calc_lines, "outside": out, "allocations": allocs, "allocation": "mass", "warnings": warnings,
        "precursors": plan,
        # Pasal 7(2): emisi instalasi ditentukan dari data aktual (Annex IV titik 2–3); prekursor bisa memakai nilai bawaan
        "determination": "actual",
        "determination_note": (
            "Data aktual instalasi (Pasal 7(2)(a)). Wajib diverifikasi verifikator terakreditasi sebelum dipakai deklaran "
            "(Pasal 8(1)). Klaim harga karbon yang benar-benar dibayar hanya untuk data aktual (Pasal 9(1))."),
        "precursor_methods": methods,
        "verification": ver,
        "carbon_price": {k: v for k, v in cp.items() if k != "warnings"},
    }
