"""Tes perhitungan batas CBAM sesuai Reg. (EU) 2023/956 sebagaimana diubah Reg. (EU) 2025/2083.

Mencakup: saringan prekursor Annex I & asal EU ETS (Annex IV titik 3), nilai bawaan + mark-up (titik 4.1), pemisahan
SEE langsung/tidak langsung (Eq. 57–58), harga karbon dibayar (Pasal 9), verifikasi (Pasal 8), faktor sesuai kebutuhan,
validasi kesiapan, serta ekspor XML yang memakai angka batas CBAM (bukan jejak karbon produk).
"""
from __future__ import annotations

import unittest
from pathlib import Path
import xml.etree.ElementTree as ET
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.aggregation import DocInput, ProductSpec, build_activity
from app.core.catalog import (
    DEFAULT_FACTORS, MARKUP_CODE, ON_DEMAND_FACTORS, annex_i_sector, ets_country, factor_in_use, precursor_default_code,
)
from app.core.engine import (
    ActivityData, FuelEntry, MaterialEntry, ProductInput, calculate, carbon_price_summary, needed_default_factors,
    precursor_plan, verification_summary,
)
from app.core.validation import validate_cbam
from app.database import Base

FACTORS = {f.code: f.value for f in DEFAULT_FACTORS}


def by_name(plan: list[dict], name: str) -> dict:
    return next(p for p in plan if p["name"] == name)


class TestAnnexI(unittest.TestCase):
    def test_sectors(self):
        cases = {
            "7208 51 20": "besi_baja", "7202 11 20": "besi_baja", "7601 10 00": "aluminium", "3105 20 10": "pupuk",
            "2814 10 00": "pupuk", "2523 29 00": "semen", "2804 10 00": "hidrogen", "2716 00 00": "listrik",
            "ex 2507 00 80": "semen", "7326 90 98": "besi_baja",
        }
        for cn, sector in cases.items():
            with self.subTest(cn=cn):
                self.assertEqual(annex_i_sector(cn)[0], sector)

    def test_not_annex_i(self):
        for cn in ("1511 10 90", "7204 10 00", "7202 30 00", "3105 60 00", "2815 12 00", "7602 00 19", "2507", "7202", ""):
            with self.subTest(cn=cn):
                self.assertIsNone(annex_i_sector(cn)[0])

    def test_ets_country(self):
        self.assertEqual(ets_country("Norwegia"), "NO")
        self.assertEqual(ets_country("no"), "NO")
        self.assertEqual(ets_country("Germany"), "DE")
        self.assertEqual(ets_country("Republik Ceko"), "CZ")
        self.assertEqual(ets_country("Swiss"), "CH")
        for c in ("Indonesia", "India", "China", "Malaysia", "", None):
            self.assertIsNone(ets_country(c))


class TestPrecursorPlan(unittest.TestCase):
    def setUp(self):
        self.f = dict(FACTORS)
        self.f[precursor_default_code("besi_baja", "dir")] = Decimal("1.50")
        self.f[precursor_default_code("besi_baja", "indir")] = Decimal("0.20")
        self.f[MARKUP_CODE] = Decimal("0.10")
        self.materials = [
            MaterialEntry("Slab India", Decimal("800"), Decimal("2.10"), "7207 12 10", "India", Decimal("1.90"), Decimal("0.20")),
            MaterialEntry("Slab Norwegia", Decimal("200"), Decimal("1.50"), "7207 12 10", "Norwegia"),
            MaterialEntry("Soda kaustik", Decimal("50"), Decimal("1.20"), "2815 12 00", "Indonesia"),
            MaterialEntry("Kaolin", Decimal("10"), Decimal("0.30"), "2507 00 80", "China"),
            MaterialEntry("Kawat baja", Decimal("5"), Decimal("0"), "7217 10 10", "China"),
            MaterialEntry("Bahan lain", Decimal("4"), Decimal("0.50")),
        ]

    def test_statuses(self):
        plan, needed = precursor_plan(self.materials, self.f)
        self.assertEqual(by_name(plan, "Slab India")["status"], "counted")
        self.assertEqual(by_name(plan, "Slab India")["method"], "supplier")
        self.assertEqual(by_name(plan, "Slab Norwegia")["status"], "counted")   # Reg. 2023/956: asal tidak mengecualikan
        self.assertEqual(by_name(plan, "Soda kaustik")["status"], "excluded")   # bukan Annex I
        self.assertEqual(by_name(plan, "Kaolin")["status"], "counted")          # 2507 00 80 termasuk Annex I (2023/956)
        self.assertEqual(by_name(plan, "Kawat baja")["method"], "default")
        self.assertEqual(by_name(plan, "Bahan lain")["status"], "unclassified")
        self.assertEqual(needed, {precursor_default_code("besi_baja", "dir"), precursor_default_code("besi_baja", "indir"),
                                  MARKUP_CODE})

    def test_split_and_default_markup(self):
        plan, _ = precursor_plan(self.materials, self.f)
        india = by_name(plan, "Slab India")
        self.assertAlmostEqual(india["emb_dir_t"], 1520.0)    # 800 × 1,90
        self.assertAlmostEqual(india["emb_indir_t"], 160.0)   # 800 × 0,20
        wire = by_name(plan, "Kawat baja")
        self.assertAlmostEqual(wire["see_dir"], 1.65)          # 1,50 × (1 + 10%)
        self.assertAlmostEqual(wire["see_indir"], 0.22)        # 0,20 × (1 + 10%)
        self.assertAlmostEqual(wire["emb_dir_t"], 8.25)
        other = by_name(plan, "Bahan lain")                    # tanpa kode CN: konservatif, SEE total → langsung
        self.assertAlmostEqual(other["emb_dir_t"], 2.0)
        self.assertEqual(other["method"], "supplier_total")

    def test_calcined_kaolin_counts(self):
        plan, _ = precursor_plan([MaterialEntry("Kaolin kalsinasi", Decimal("10"), Decimal("0.30"), "25070080", "China")], self.f)
        self.assertEqual(plan[0]["status"], "counted")

    def test_on_demand_factor_use(self):
        code = precursor_default_code("aluminium", "dir")
        self.assertIn(code, ON_DEMAND_FACTORS)
        self.assertFalse(factor_in_use(code, set()))
        self.assertTrue(factor_in_use(code, set(), {code}))
        self.assertFalse(factor_in_use(code, {"material"}, {code}))
        self.assertTrue(factor_in_use("diesel_co2", set()))


class TestCbamBoundary(unittest.TestCase):
    """Contoh halaman 7 ringkasan: AttrEm 150 t, slab India 800 t × 2,10, slab Norwegia dikeluarkan, AL 950 t."""

    def act(self, **info) -> ActivityData:
        litres = Decimal("150") * 1000 / FACTORS["diesel_co2"]  # 150 t CO2 dari genset solar
        return ActivityData(
            fuels=[FuelEntry("solar", litres), FuelEntry("solar", Decimal("1000"), mobile=True)],
            materials=[MaterialEntry("Slab India", Decimal("800"), Decimal("2.10"), "72071210", "India"),
                       MaterialEntry("Slab Norwegia", Decimal("200"), Decimal("1.50"), "72071210", "NO")],
            products=[ProductInput("BAJA", "Produk baja", Decimal("950"))],
            excluded={"listrik": "tidak ada", "pupuk": "x", "pome": "x", "lahan": "x", "b3": "x", "transport": "x"},
            cbam_info=info,
        )

    def test_see_matches_worked_example(self):
        cb = calculate(self.act(), FACTORS, "AR5", "mass").cbam
        # Reg. 2023/956 teks asli: slab asal Norwegia ikut dihitung sebagai prekursor
        self.assertEqual(cb["embedded_total_t"], 2130)
        self.assertEqual(cb["precursor_dir_t"], 1980)
        self.assertAlmostEqual(cb["allocations"][0]["see_total"], 2.24211)
        self.assertEqual(cb["certificates"]["gross"], 2130)  # 1 sertifikat = 1 t CO2e
        keys = {o["key"] for o in cb["outside"]}
        self.assertIn("bbm_mobile", keys)
        self.assertEqual(cb["determination"], "actual")
        self.assertEqual(cb["verification"]["status"], "unverified")
        self.assertEqual(cb["carbon_price"]["status"], "unset")

    def test_carbon_price_and_verification(self):
        info = {
            "verification": {"status": "verified", "verifier_name": "PT Verifikasi", "accreditation_id": "LVV-001",
                             "report_date": "2027-03-01"},
            "carbon_price": {"status": "paid", "entries": [{
                "country": "Indonesia", "instrument": "Pajak karbon", "currency": "IDR", "price_per_t": "34000",
                "rebate_per_t": "0", "fx_per_eur": "17000", "covered_t": "100", "evidence": "SSP 2026",
                "certifier_name": "KAP X", "certifier_contact": "x@example.com"}]},
        }
        cb = calculate(self.act(**info), FACTORS, "AR5", "mass").cbam
        self.assertTrue(cb["verification"]["verified"])
        self.assertEqual(cb["carbon_price"]["effective_eur_per_t"], 2.0)   # 34.000 ÷ 17.000
        self.assertEqual(cb["carbon_price"]["paid_eur_total"], 200.0)      # × 100 t
        self.assertAlmostEqual(cb["allocations"][0]["carbon_price_eur_per_t"], 0.21)  # 200 ÷ 950

    def test_summaries(self):
        self.assertEqual(carbon_price_summary({"status": "none"}, Decimal(10))["status"], "none")
        self.assertFalse(verification_summary({"status": "verified", "verifier_name": "A"})["verified"])

    def test_needed_factors_follow_activity(self):
        act = self.act()
        self.assertEqual(needed_default_factors(act), set())
        act.materials.append(MaterialEntry("Paku", Decimal("1"), Decimal("0"), "7317 00 20", "China"))
        self.assertEqual(needed_default_factors(act), set())  # 7317 bukan Annex I
        act.materials.append(MaterialEntry("Baut", Decimal("1"), Decimal("0"), "7318 15 90", "China"))
        self.assertIn(precursor_default_code("besi_baja", "dir"), needed_default_factors(act))


class TestCbamValidation(unittest.TestCase):
    def test_issues(self):
        act = ActivityData(materials=[MaterialEntry("Baut", Decimal("1"), Decimal("0"), "73181590", "China"),
                                      MaterialEntry("Bahan", Decimal("1"), Decimal("1"))],
                           cbam_info={"carbon_price": {"status": "paid", "entries": [{"price_per_t": "1", "covered_t": "1"}]},
                                      "verification": {"status": "verified"}})
        codes = {i.code: i.severity for i in validate_cbam(act, FACTORS, {"legal_id": True})}
        self.assertEqual(codes["PRECURSOR_DEFAULT_EMPTY"], "critical")
        self.assertEqual(codes["PRECURSOR_NO_CN"], "warning")
        self.assertEqual(codes["CBAM_CARBON_PRICE_INCOMPLETE"], "critical")
        self.assertEqual(codes["CBAM_VERIFICATION_INCOMPLETE"], "critical")
        self.assertEqual(codes["CBAM_REGISTRATION_INCOMPLETE"], "warning")

    def test_material_fields_from_documents(self):
        doc = DocInput(1, "material", "approved", items=[{"material_name": "Slab", "quantity_t": "10", "cn_code": "7207 12 10",
                                                         "country": "India", "see_supplier_dir": "1.9", "see_supplier_indir": "0.2"}])
        act = build_activity([doc], [ProductSpec("CPO", "CPO", Decimal(1))], FACTORS)
        m = act.materials[0]
        self.assertEqual((m.cn_code, m.country, m.see_dir, m.see_indir, m.see), ("7207 12 10", "India", Decimal("1.9"),
                                                                                Decimal("0.2"), Decimal("2.1")))


class TestXmlExport(unittest.TestCase):
    """Berkas komunikasi emisi harus memuat angka batas CBAM, bukan jejak karbon produk."""

    def test_xml_uses_cbam_numbers(self):
        from app.models import Calculation, Company, Facility, Product, ReportingPeriod
        from app.services.reports import build_xml, build_xlsx

        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            company = Company(name="PT Uji Sawit", legal_id="NIB-123", address="Jl. Kebun 1", main_activity="Pengolahan TBS",
                              parent_company="PT Induk", parent_legal_id="NIB-999")
            db.add(company)
            db.flush()
            db.add(Facility(company_id=company.id, name="PKS 1", type="pabrik", latitude=Decimal("1.234567"),
                            longitude=Decimal("101.765432")))
            db.add(Product(company_id=company.id, code="CPO", name="Crude Palm Oil", cn_code="1511 10 90"))
            period = ReportingPeriod(company_id=company.id, year=2026)
            db.add(period)
            db.flush()
            act = ActivityData(fuels=[FuelEntry("solar", Decimal("10000"))], electricity_purchased_mwh=Decimal("100"),
                               n_applied_t=Decimal("50"), pome_volume_m3=Decimal("1000"), pome_delta_cod_kg_m3=Decimal("45"),
                               products=[ProductInput("CPO", "Crude Palm Oil", Decimal("1000"))],
                               cbam_info={"carbon_price": {"status": "none"}})
            res = calculate(act, FACTORS, "AR5", "economic")
            calc = Calculation(company_id=company.id, period_id=period.id, version=1, gwp_set="AR5", allocation_method="economic",
                               direct_t=res.direct_t, indirect_t=res.indirect_t, upstream_t=res.upstream_t, total_t=res.total_t,
                               factors_snapshot={}, result=res.to_dict())
            db.add(calc)
            db.flush()
            root = ET.fromstring(build_xml(db, period, calc))
            xlsx = build_xlsx(db, period, calc)
        engine.dispose()

        cb = res.cbam
        good = root.find("Goods/Good")
        self.assertEqual(good.get("annexI"), "false")
        self.assertEqual(good.findtext("SpecificEmbeddedEmissionsTotal"), f"{cb['allocations'][0]['see_total']:.5f}")
        self.assertNotEqual(float(good.findtext("SpecificEmbeddedEmissionsTotal")), res.allocations[0].see_total)
        self.assertEqual(root.findtext("InstallationTotals/EmbeddedTotal"), str(cb["embedded_total_t"]))
        self.assertLess(cb["embedded_total_t"], float(res.total_t))  # jejak karbon (CH4, N2O) tidak ikut
        self.assertEqual(root.findtext("Operator/RegistrationNumber"), "NIB-123")
        self.assertEqual(root.findtext("Operator/ControllingEntity/Name"), "PT Induk")
        self.assertEqual(root.findtext("Installations/Installation/Latitude"), "1.234567")
        self.assertEqual(root.find("CarbonPricePaid").get("status"), "none")
        self.assertEqual(root.find("Methodology/Verification").get("status"), "unverified")
        self.assertTrue(xlsx.startswith(b"PK"))
        # sertifikat CBAM: 1 sertifikat = 1 t CO2e
        self.assertEqual(root.findtext("CBAMCertificates/GrossCertificates"), str(cb["embedded_total_t"]))
        import io as _io
        from openpyxl import load_workbook
        wb = load_workbook(_io.BytesIO(xlsx))
        self.assertIn("Sertifikat CBAM", wb.sheetnames)
        self.assertIn("Sertifikat per produk", wb.sheetnames)


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------------------------------------------------
# Perbaikan lanjutan: faktor hilang, pembulatan, kode HS/BTKI, nilai bawaan per negara, dan alur kunci periode lengkap
# ---------------------------------------------------------------------------------------------------------------------
class TestRobustness(unittest.TestCase):
    def test_missing_factors_raise(self):
        from app.core.engine import CalculationError
        products = [ProductInput("CPO", "CPO", Decimal(100))]
        cases = [
            ("grid_ef", ActivityData(electricity_purchased_mwh=Decimal(10), products=products)),
            ("peat_co2", ActivityData(peat_area_ha=Decimal(5), products=products)),
            ("truck_tkm", ActivityData(transport_tkm=Decimal(1000), products=products)),
        ]
        for code, act in cases:
            with self.subTest(code=code):
                f = {k: v for k, v in FACTORS.items() if k != code}
                with self.assertRaises(CalculationError):
                    calculate(act, f, "AR5", "mass")
        # kegiatan tidak ada → faktor yang hilang tidak dibutuhkan
        f = {k: v for k, v in FACTORS.items() if k not in ("peat_co2", "truck_tkm")}
        calculate(ActivityData(products=products), f, "AR5", "mass")

    def test_rounded_totals_add_up(self):
        litres = Decimal("110.6") * 1000 / FACTORS["diesel_co2"]
        act = ActivityData(fuels=[FuelEntry("solar", litres)], electricity_purchased_mwh=Decimal("0.6") / FACTORS["grid_ef"],
                           materials=[MaterialEntry("Baut", Decimal("1"), Decimal("0"), "73181590", "China", Decimal("27.6"),
                                                    Decimal("0.4"))],
                           products=[ProductInput("CPO", "CPO", Decimal(100))])
        cb = calculate(act, FACTORS, "AR5", "mass").cbam
        self.assertEqual(cb["embedded_dir_t"], cb["attr_dir_t"] + cb["precursor_dir_t"])
        self.assertEqual(cb["embedded_indir_t"], cb["attr_indir_t"] + cb["precursor_indir_t"])
        self.assertEqual(cb["embedded_total_t"], cb["embedded_dir_t"] + cb["embedded_indir_t"])
        self.assertEqual(cb["precursor_t"], cb["precursor_dir_t"] + cb["precursor_indir_t"])

    def test_hs_and_btki_codes(self):
        cases = {"7306.30": "besi_baja", "2523.29.90": "semen", "2804.10.00": "hidrogen", "2716.00.00": "listrik",
                 "2814.10.00": "pupuk", "2601.12.00": "besi_baja", "7202.11.00": "besi_baja"}
        for cn, sector in cases.items():
            with self.subTest(cn=cn):
                self.assertEqual(annex_i_sector(cn)[0], sector)
        for cn in ("3105.60.00", "2507.00", "7204.10.00", "1511.10.00"):
            with self.subTest(cn=cn):
                self.assertIsNone(annex_i_sector(cn)[0])


class TestCountryDefaults(unittest.TestCase):
    def test_country_specific_default_preferred(self):
        f = dict(FACTORS)
        f[precursor_default_code("besi_baja", "dir")] = Decimal("2.0")
        f[precursor_default_code("besi_baja", "indir")] = Decimal("0.3")
        f[precursor_default_code("besi_baja", "dir", "CN")] = Decimal("1.5")
        f[precursor_default_code("besi_baja", "indir", "CN")] = Decimal("0.1")
        f[MARKUP_CODE] = Decimal("0")
        mats = [MaterialEntry("Baut China", Decimal("10"), Decimal("0"), "73181590", "Tiongkok"),
                MaterialEntry("Baut India", Decimal("10"), Decimal("0"), "73181590", "India")]
        plan, needed = precursor_plan(mats, f)
        cn, ind = by_name(plan, "Baut China"), by_name(plan, "Baut India")
        self.assertEqual(cn["default_basis"], "country:CN")
        self.assertAlmostEqual(cn["see_dir"], 1.5)
        self.assertEqual(ind["default_basis"], "sector")      # belum ada nilai bawaan India → sektor
        self.assertAlmostEqual(ind["see_dir"], 2.0)
        self.assertIn("prec_def_besi_baja_dir_CN", needed)
        self.assertIn("prec_def_besi_baja_dir", needed)
        self.assertTrue(factor_in_use("prec_def_besi_baja_dir_CN", set(), needed))
        self.assertFalse(factor_in_use("prec_def_besi_baja_dir_IN", set(), needed))


class TestLockFlow(unittest.TestCase):
    """Alur lengkap lewat fungsi router: data lengkap → data CBAM → kalkulasi → kunci → pernyataan final → cek publik."""

    def test_full_flow(self):
        from fastapi import HTTPException

        from app.deps import Ctx
        from app.models import AdminCompany, Document, EmissionFactor, ExtractedField, User
        from app.routers import factors as factors_router
        from app.routers import periods as periods_router
        from app.schemas import CalculateIn, CbamInfoIn, PrecursorDefaultIn, RegisterIn
        from app.services import statement as stmt
        from app.services.setup import register_company, seed_document_types

        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            seed_document_types(db)
            user, company = register_company(db, RegisterIn.model_validate({
                "company": {"name": "PT Sawit Lengkap", "legal_id": "NIB-77", "address": "Jl. Pabrik 7",
                            "main_activity": "Pengolahan TBS menjadi CPO dan PKO"},
                "facilities": [{"name": "PKS 1", "type": "pabrik", "latitude": "0.512346", "longitude": "101.447779"}],
                "products": [{"code": "CPO", "name": "Crude Palm Oil", "price_per_kg": "12000"},
                             {"code": "PKO", "name": "Palm Kernel Oil", "price_per_kg": "15000"}],
                "account": {"name": "Operator", "email": "op@example.com", "password": "rahasia123"}, "first_year": 2026}))
            admin = User(name="Peninjau", email="adm@example.com", password_hash="x", role="admin")
            db.add(admin)
            db.flush()
            db.add(AdminCompany(admin_id=admin.id, company_id=company.id))
            db.commit()
            period = periods_router.list_periods(Ctx(user, company.id), db)[0]
            op, adm = Ctx(user, company.id), Ctx(admin, company.id)

            def doc(code: str, items: list[dict]):
                d = Document(company_id=company.id, period_id=period.id, type_code=code, original_name=f"{code}.pdf",
                             stored_path="x", sha256=code.ljust(64, "0"), status="approved")
                db.add(d)
                db.flush()
                for i, it in enumerate(items):
                    for k, v in it.items():
                        n = isinstance(v, (int, float))
                        db.add(ExtractedField(document_id=d.id, item=i, key=k, label=k, confirmed=True,
                                              value_num=Decimal(str(v)) if n else None, value_text=None if n else v))
            months = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
            doc("produksi", [{"ffb_processed_t": 128000, "cpo_t": 26400, "pko_t": 2640}])
            doc("listrik", [{"kwh_purchased": 202000, "billing_month": f"{m} 2026"} for m in months])
            doc("bbm", [{"fuel_type": "Solar", "volume_l": 41200, "usage": "genset pabrik"},
                        {"fuel_type": "Biosolar B40", "volume_l": 22600, "usage": "truk"}])
            doc("pupuk", [{"fertilizer_type": "Urea", "mass_kg": 1800000, "n_content_pct": 46}])
            doc("lahan", [{"block": "A1", "area_ha": 3000, "soil_type": "mineral"}])
            doc("pome", [{"volume_m3": 76800, "cod_in_mgl": 50000, "cod_out_mgl": 2800}])
            doc("material", [{"material_name": "Baut baja", "quantity_t": 10, "cn_code": "7318.15.90", "country": "Tiongkok"},
                             {"material_name": "Soda kaustik", "quantity_t": 40, "cn_code": "2815.12.00", "country": "Indonesia",
                              "see_supplier": 1.2}])
            db.commit()

            # admin: nilai bawaan baja untuk Tiongkok + mark-up, lalu setujui semua faktor
            factors_router.upsert_precursor_default(PrecursorDefaultIn(sector="besi_baja", country="CN", value_dir=Decimal("1.8"),
                                                                       value_indir=Decimal("0.3"), source="Uji: angka rekaan"), adm, db)
            ready0 = {r["key"]: r["ok"] for r in periods_router.get_cbam_info(period.id, op, db)["readiness"]}
            self.assertFalse(ready0["grid_factor"])  # nilai awal 0,87 belum diganti → belum siap
            for f in db.query(EmissionFactor).filter_by(company_id=company.id):
                if f.code == "grid_ef":
                    factors_router.update_factor(f.id, factors_router.FactorUpdate(value=Decimal("0.80"), source="Uji: nilai resmi rekaan"), adm, db)
                if f.code == "prec_def_markup":
                    factors_router.update_factor(f.id, factors_router.FactorUpdate(value=Decimal("0.1"), source="Uji: rekaan"), adm, db)
                factors_router.approve_factor(f.id, adm, db)

            periods_router.put_cbam_info(period.id, CbamInfoIn.model_validate({
                "verification": {"status": "verified", "verifier_name": "PT Verifikasi", "accreditation_id": "KAN-LVV-01",
                                 "report_date": "2027-02-10"},
                "carbon_price": {"status": "none", "entries": []}}), op, db)
            calc = periods_router.calculate_period(period.id, CalculateIn(), op, db)
            ins = periods_router.get_dashboard(period.id, op, db)["insights"]
            self.assertEqual([y["year"] for y in ins["years"]], [period.year])
            self.assertEqual(len(ins["versions"]), 1)
            self.assertAlmostEqual(ins["ffb_processed_t"], 128000)
            self.assertAlmostEqual(ins["versions"][0]["total_t"], calc["total_t"], places=3)
            cb = calc["cbam"]
            baut = next(p for p in cb["precursors"] if p["name"] == "Baut baja")
            self.assertEqual(baut["default_basis"], "country:CN")
            self.assertAlmostEqual(baut["see_dir"], 1.98)            # 1,8 × 1,1
            self.assertEqual(cb["precursor_t"], 23)                   # 10 × (1,98 + 0,33) = 23,1
            self.assertFalse(calc["has_draft_factors"])

            gates = {g["key"]: g for g in periods_router.get_gates(period.id, adm, db)}
            self.assertTrue(all(g["ok"] for g in gates.values()), {k: g["note"] for k, g in gates.items() if not g["ok"]})
            ready = periods_router.get_cbam_info(period.id, op, db)["readiness"]
            self.assertTrue(all(r["ok"] for r in ready), [r for r in ready if not r["ok"]])

            self.assertEqual(periods_router.lock_period(period.id, adm, db)["status"], "locked")
            st = periods_router.get_statement(period.id, adm, db)
            self.assertEqual(st["status"], "final")
            self.assertEqual(st["cbam"]["embedded_total_t"], cb["embedded_total_t"])
            self.assertTrue(st["cbam"]["verification"]["verified"])
            public = stmt.verify(db, st["code"])
            self.assertEqual(public["status"], "valid")
            self.assertEqual(public["cbam"]["embedded_total_t"], cb["embedded_total_t"])

            root = ET.fromstring(periods_router.export_xml(period.id, op, db).body)
            self.assertEqual(root.get("status"), "final")
            self.assertEqual(root.findtext("InstallationTotals/EmbeddedTotal"), str(cb["embedded_total_t"]))
            self.assertEqual(root.find("Precursors/Precursor").findtext("DefaultValueBasis"), "country:CN")

            # setelah dikunci, data CBAM dan kalkulasi tidak bisa diubah
            with self.assertRaises(HTTPException) as e:
                periods_router.put_cbam_info(period.id, CbamInfoIn.model_validate(
                    {"verification": {"status": "unverified"}, "carbon_price": {"status": "none"}}), op, db)
            self.assertEqual(e.exception.status_code, 409)
            with self.assertRaises(HTTPException):
                periods_router.calculate_period(period.id, CalculateIn(), op, db)
        engine.dispose()


class TestReadingCbamFields(unittest.TestCase):
    """Pembacaan kolom prekursor CBAM dari dokumen (kode CN/HS, negara asal, SEE langsung/tidak langsung)."""

    @staticmethod
    def read(text: str) -> dict:
        from app.core.extraction import extract
        from app.core.layout import layout_from_text
        res = extract(layout_from_text(text), "material")
        return {k: f.value for k, f in res.items[0].items()} if res.items else {}

    def test_certificate_fields(self):
        got = self.read("SERTIFIKAT EMISI TERTANAM PREKURSOR (CBAM)\nNama material: Slab baja karbon\nKode CN: 7207 12 10\n"
                        "Negara asal: Tiongkok\nKuantitas dikirim: 120,50 t\nSEE langsung: 1,850 t CO2e/t\n"
                        "SEE tidak langsung: 0,240 t CO2e/t")
        self.assertEqual(got["cn_code"], "7207 12 10")
        self.assertEqual(got["country"], "Tiongkok")
        self.assertEqual(Decimal(got["quantity_t"]), Decimal("120.50"))
        self.assertEqual(Decimal(got["see_supplier_dir"]), Decimal("1.850"))
        self.assertEqual(Decimal(got["see_supplier_indir"]), Decimal("0.240"))

    def test_ocr_glued_country_and_net_mass(self):
        got = self.read("EMBEDDED EMISSIONS COMMUNICATION\nGoods   Steel coil   CN code   7208 39 00   Country of origlindia\n"
                        "Net mass   289.9 t")
        self.assertEqual(got["country"], "India")
        self.assertEqual(Decimal(got["quantity_t"]), Decimal("289.9"))

    def test_two_word_label_and_merged_next_label(self):
        got = self.read("LAMPIRAN DATA EMISI PEMASOK\nUraian barang   Rangka baja konstruksi Pos tarif (HS)   7308.90.99\n"
                        "Asal barang   Thailand   Berat bersih   78,5 ton")
        self.assertEqual(got["material_name"], "Rangka baja konstruksi")
        self.assertEqual(got["country"], "Thailand")

    def test_impossible_see_is_rejected(self):
        got = self.read("Nama material: Plat baja\nKuantitas: 10 t\nSEE: 7308,9 t CO2e/t")
        self.assertNotIn("see_supplier", got)

    def test_country_word_boundary(self):
        from app.core.catalog import country_in_text
        self.assertIsNone(country_in_text("Asal barang: gudang perusahaan"))
        self.assertEqual(country_in_text("Country of origlindia"), "India")


class TestHardening(unittest.TestCase):
    """Pengaman dari evaluasi: angka foto wajib dicek, angka janggal antarbulan, batas login, secret JWT."""

    def test_ocr_values_need_confirmation(self):
        from app.core.validation import validate_document
        fields = {"material_name": "Plat baja", "quantity_t": Decimal("1289.9")}
        conf = {"material_name": 0.9, "quantity_t": 0.9}
        codes = [i.code for i in validate_document("material", fields, conf, {"quantity_t": False}, ocr=True)]
        self.assertIn("OCR_UNCONFIRMED", codes)
        codes = [i.code for i in validate_document("material", fields, conf, {"quantity_t": True}, ocr=True)]
        self.assertNotIn("OCR_UNCONFIRMED", codes)
        codes = [i.code for i in validate_document("material", fields, conf, {"quantity_t": False}, ocr=False)]
        self.assertNotIn("OCR_UNCONFIRMED", codes)  # PDF/Excel: keyakinan tinggi tetap cukup

    def test_electricity_outlier(self):
        from app.core.validation import validate_period
        months = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun"]
        items = [{"kwh_purchased": 200000, "billing_month": f"{m} 2026"} for m in months]
        items[3]["kwh_purchased"] = 2000000  # salah baca: satu digit tambahan
        doc = DocInput(1, "listrik", "approved", items=items, name="pln.pdf")
        act = build_activity([doc], [ProductSpec("CPO", "CPO", Decimal(1))], FACTORS)
        issues = [i for i in validate_period([doc], act, 2026, {}) if i.code == "ELEC_OUTLIER"]
        self.assertEqual(len(issues), 1)
        self.assertIn("Apr", issues[0].title)

    def test_submit_blocks_unconfirmed_ocr_values(self):
        from fastapi import HTTPException

        from app.deps import Ctx
        from app.models import Document, ExtractedField
        from app.routers import documents as docs_router
        from app.schemas import RegisterIn
        from app.services.setup import register_company, seed_document_types

        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            seed_document_types(db)
            user, company = register_company(db, RegisterIn.model_validate({
                "company": {"name": "PT Uji Foto"}, "products": [{"code": "CPO", "name": "CPO"}],
                "account": {"name": "Op", "email": "foto@example.com", "password": "rahasia123"}, "first_year": 2026}))
            db.commit()
            period = db.query(__import__("app.models", fromlist=["ReportingPeriod"]).ReportingPeriod).one()
            doc = Document(company_id=company.id, period_id=period.id, type_code="material", original_name="foto.jpg",
                           stored_path="x", sha256="f" * 64, status="needs_review", extract_method="ocr")
            db.add(doc)
            db.flush()
            q = ExtractedField(document_id=doc.id, key="quantity_t", label="Kuantitas", value_num=Decimal("1289.9"),
                               confidence=0.9, confirmed=False)
            db.add_all([ExtractedField(document_id=doc.id, key="material_name", label="Nama material", value_text="Plat",
                                       confidence=0.9, confirmed=True), q])
            db.commit()
            ctx = Ctx(user, company.id)
            with self.assertRaises(HTTPException) as e:
                docs_router.submit_doc(doc.id, ctx, db)
            self.assertEqual(e.exception.status_code, 422)
            q.confirmed = True
            db.commit()
            self.assertEqual(docs_router.submit_doc(doc.id, ctx, db).status, "validated")
        engine.dispose()

    def test_login_rate_limit(self):
        from app.routers import auth
        keys = ["email:uji-batas@example.com", "ip:203.0.113.9"]
        auth._clear_failures(keys)
        for _ in range(8):
            self.assertEqual(auth._blocked_for(keys), 0)
            auth._record_failure(keys)
        self.assertGreater(auth._blocked_for(keys), 0)
        auth._clear_failures(keys)
        self.assertEqual(auth._blocked_for(keys), 0)

    def test_weak_jwt_secret(self):
        from app.config import Settings
        self.assertTrue(Settings(jwt_secret="ganti-dengan-string-acak-panjang").weak_secret)
        self.assertTrue(Settings(jwt_secret="ganti-dengan-string-acak-minimal-32-karakter").weak_secret)
        self.assertTrue(Settings(jwt_secret="pendek").weak_secret)
        self.assertFalse(Settings(jwt_secret="k" * 48).weak_secret)


class TestSeeTotalConflict(unittest.TestCase):
    def test_conflicting_total_is_dropped(self):
        from app.core.extraction import extract
        from app.core.layout import layout_from_text
        res = extract(layout_from_text("SERTIFIKAT EMISI TERTANAM PREKURSOR\nKuantitas dikirim: 18,5 t\n"
                                       "SEE langsung: 1,920 t CO2e/t\nSEE tidak langsung: 0,310 t CO2e/t"), "material")
        it = {k: f.value for k, f in res.items[0].items()}
        self.assertNotIn("see_supplier", it)
        self.assertEqual(Decimal(it["see_supplier_dir"]), Decimal("1.920"))


class TestMessages(unittest.TestCase):
    """Jalur pesan: review (perusahaan ↔ admin) dan support (perusahaan ↔ superadmin), hak akses, dan belum dibaca."""

    def test_channels_and_unread(self):
        from fastapi import HTTPException

        from app.models import AdminCompany, User
        from app.routers import messages as msg
        from app.schemas import RegisterIn
        from app.services.setup import register_company, seed_document_types

        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            seed_document_types(db)
            co, company = register_company(db, RegisterIn.model_validate({
                "company": {"name": "PT Pesan"}, "products": [{"code": "CPO", "name": "CPO"}],
                "account": {"name": "Rina", "email": "rina@example.com", "password": "rahasia123"}, "first_year": 2026}))
            _, other = register_company(db, RegisterIn.model_validate({
                "company": {"name": "PT Lain"}, "products": [{"code": "CPO", "name": "CPO"}],
                "account": {"name": "Lain", "email": "lain@example.com", "password": "rahasia123"}, "first_year": 2026}))
            adm = User(name="Budi", email="budi@example.com", password_hash="x", role="admin")
            sa = User(name="Sys", email="sys@example.com", password_hash="x", role="superadmin")
            db.add_all([adm, sa])
            db.flush()
            db.add(AdminCompany(admin_id=adm.id, company_id=company.id))
            db.commit()
            cid = company.id

            msg.send(cid, "review", msg.MessageIn(body="Tagihan Juli sudah kami unggah ulang."), co, db)
            msg.send(cid, "support", msg.MessageIn(body="Mohon kategori B3 dinyatakan tidak berlaku."), co, db)
            self.assertEqual(msg.unread_total(adm, db)["unread"], 2)   # admin membaca kedua jalur
            self.assertEqual(msg.unread_total(sa, db)["unread"], 1)    # superadmin hanya support
            self.assertEqual(msg.unread_total(co, db)["unread"], 0)    # pesan sendiri tidak dihitung

            t = msg.read_thread(cid, "support", 0, adm, db)
            self.assertFalse(t["can_write"])                            # admin hanya membaca jalur support
            with self.assertRaises(HTTPException):
                msg.send(cid, "support", msg.MessageIn(body="x"), adm, db)
            with self.assertRaises(HTTPException):
                msg.read_thread(cid, "review", 0, sa, db)               # superadmin tidak membaca jalur review
            with self.assertRaises(HTTPException):
                msg.read_thread(other.id, "review", 0, adm, db)         # admin tidak ditugaskan ke PT Lain
            with self.assertRaises(HTTPException):
                msg.read_thread(other.id, "review", 0, co, db)          # perusahaan lain

            msg.read_thread(cid, "review", 0, adm, db)
            self.assertEqual(msg.unread_total(adm, db)["unread"], 0)
            msg.send(cid, "review", msg.MessageIn(body="Sudah saya setujui."), adm, db)
            self.assertEqual(msg.unread_total(co, db)["unread"], 1)
            rows = msg.read_thread(cid, "review", 0, co, db)["messages"]
            self.assertEqual([m["sender_name"] for m in rows], ["Rina", "Budi"])
            self.assertEqual(msg.unread_total(co, db)["unread"], 0)
        engine.dispose()


class TestMessageAttachments(unittest.TestCase):
    """Lampiran pesan: cek isi berkas, hak akses, dan pemindahan ke dokumen periode."""

    def test_attachments(self):
        import asyncio
        import io
        import tempfile

        from fastapi import BackgroundTasks, HTTPException, UploadFile

        from app.config import get_settings
        from app.models import AdminCompany, Document, ReportingPeriod, User
        from app.routers import messages as msg
        from app.schemas import RegisterIn
        from app.services.setup import register_company, seed_document_types

        settings = get_settings()
        old_dir = settings.storage_dir
        tmp = tempfile.TemporaryDirectory()
        settings.storage_dir = Path(tmp.name)
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        try:
            with Session(engine) as db:
                seed_document_types(db)
                co, company = register_company(db, RegisterIn.model_validate({
                    "company": {"name": "PT Lampiran"}, "products": [{"code": "CPO", "name": "CPO"}],
                    "account": {"name": "Rina", "email": "rina2@example.com", "password": "rahasia123"}, "first_year": 2026}))
                other, _ = register_company(db, RegisterIn.model_validate({
                    "company": {"name": "PT Lain"}, "products": [{"code": "CPO", "name": "CPO"}],
                    "account": {"name": "Lain", "email": "lain2@example.com", "password": "rahasia123"}, "first_year": 2026}))
                adm = User(name="Budi", email="budi2@example.com", password_hash="x", role="admin")
                sa = User(name="Sys", email="sys2@example.com", password_hash="x", role="superadmin")
                db.add_all([adm, sa])
                db.flush()
                db.add(AdminCompany(admin_id=adm.id, company_id=company.id))
                db.commit()
                cid = company.id
                up = lambda name, data: UploadFile(io.BytesIO(data), filename=name)  # noqa: E731

                with self.assertRaises(HTTPException) as e:  # teks yang menyamar sebagai PDF
                    asyncio.run(msg.upload_attachments(cid, "review", [up("tagihan.pdf", b"bukan pdf")], co, db))
                self.assertEqual(e.exception.status_code, 415)
                att = asyncio.run(msg.upload_attachments(cid, "review", [up("Tagihan Juli.pdf", b"%PDF-1.4\n%uji\n")], co, db))[0]
                m = msg.send(cid, "review", msg.MessageIn(body="", attachment_ids=[att["id"]]), co, db)
                self.assertEqual(m["attachments"][0]["name"], "Tagihan Juli.pdf")
                with self.assertRaises(HTTPException):  # lampiran tidak bisa dikirim dua kali
                    msg.send(cid, "review", msg.MessageIn(body="lagi", attachment_ids=[att["id"]]), co, db)

                self.assertEqual(msg.download_attachment(att["id"], adm, db).status_code, 200)
                for who in (sa, other):  # superadmin tidak membaca jalur review; perusahaan lain
                    with self.assertRaises(HTTPException):
                        msg.download_attachment(att["id"], who, db)
                with self.assertRaises(HTTPException):  # hanya perusahaan yang bisa memindahkan
                    msg.promote_attachment(att["id"], msg.PromoteIn(period_id=1), BackgroundTasks(), adm, db)

                pid = db.query(ReportingPeriod).filter_by(company_id=cid).one().id
                r = msg.promote_attachment(att["id"], msg.PromoteIn(period_id=pid), BackgroundTasks(), co, db)
                doc = db.get(Document, r["document_id"])
                self.assertEqual((doc.status, doc.original_name, doc.period_id), ("uploaded", "Tagihan Juli.pdf", pid))
                with self.assertRaises(HTTPException):  # tidak bisa dipindahkan dua kali
                    msg.promote_attachment(att["id"], msg.PromoteIn(period_id=pid), BackgroundTasks(), co, db)
            engine.dispose()
        finally:
            settings.storage_dir = old_dir
            tmp.cleanup()
