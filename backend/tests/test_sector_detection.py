"""Deteksi sektor CBAM dari kode CN produk dan perilaku perhitungan per sektor."""
import unittest
from decimal import Decimal as D

from pydantic import ValidationError

from app.core.aggregation import DocInput, ProductSpec, build_activity, process_kind
from app.core.catalog import DEFAULT_FACTORS, detect_sectors, product_sector, sector_mismatch
from app.core.engine import calculate
from app.core.validation import requirements
from app.schemas import ProductIn

F = {x.code: x.value for x in DEFAULT_FACTORS}


def doc(i, code, items):
    return DocInput(i, code, "approved", items=items, name=f"{code}-{i}")


class TestDetection(unittest.TestCase):
    def test_product_sector(self):
        self.assertEqual(product_sector("1511 10"), "sawit")
        self.assertEqual(product_sector("1513 21"), "sawit")
        self.assertEqual(product_sector("7208 51 20"), "besi_baja")
        self.assertEqual(product_sector("2523 29"), "semen")
        self.assertEqual(product_sector("7601 10"), "aluminium")
        self.assertEqual(product_sector("3102 10"), "pupuk")
        self.assertIsNone(product_sector("7204 41"))  # skrap dikecualikan
        self.assertIsNone(product_sector(""))

    def test_detect_summary(self):
        det = detect_sectors([{"code": "HRC", "name": "Hot rolled", "cn_code": "7208 51 20"},
                              {"code": "PIPA", "name": "Pipa", "cn_code": "7306 30"}])
        self.assertEqual(det["primary"], "besi_baja")
        self.assertFalse(det["is_palm"])
        self.assertIn("Besi & baja (dari 2 produk)", det["summary"])
        palm = detect_sectors([{"code": "CPO", "name": "CPO", "cn_code": "1511 10"}])
        self.assertTrue(palm["is_palm"])
        self.assertFalse(palm["annex_i"])
        self.assertIn("bukan barang Annex I", palm["summary"])
        # tanpa kode CN: perilaku lama (dianggap sawit)
        self.assertTrue(detect_sectors([{"code": "CPO", "name": "CPO", "cn_code": None}])["is_palm"])

    def test_mismatch(self):
        steel = detect_sectors([{"code": "HRC", "name": "x", "cn_code": "7208 51 20"}])
        self.assertIsNotNone(sector_mismatch("Kelapa sawit (CPO/PKO)", steel))
        self.assertIsNone(sector_mismatch("Besi & baja", steel))
        self.assertIsNotNone(sector_mismatch("Semen", steel))
        self.assertIsNone(sector_mismatch("Lainnya", steel))

    def test_cn_validation(self):
        self.assertEqual(ProductIn(code="HRC", name="Baja", cn_code="7208.51.20").cn_code, "7208.51.20")
        self.assertIsNone(ProductIn(code="HRC", name="Baja", cn_code="  ").cn_code)
        for bad in ("72", "abc1234", "72085120999"):
            with self.assertRaises(ValidationError):
                ProductIn(code="HRC", name="Baja", cn_code=bad)


class TestSectorCalculation(unittest.TestCase):
    def _run(self, cn, process_items, kwh=100000, gwp="AR5"):
        docs = [doc(1, "listrik", [{"kwh_purchased": kwh}]),
                doc(2, "produksi", [{"prd_t": 1000}]),
                doc(3, "proses", process_items)]
        act = build_activity(docs, [ProductSpec("PRD", "Produk", D(1), cn)], F,
                             excluded={"lahan": "x", "pupuk": "x", "pome": "x"})
        return calculate(act, F, gwp, "mass")

    def test_process_kinds(self):
        self.assertEqual(process_kind("Kalsinasi CaCO3"), "caco3")
        self.assertEqual(process_kind("dolomit"), "dolomit")
        self.assertEqual(process_kind("Anoda karbon"), "karbon")
        self.assertEqual(process_kind("CF₄"), "cf4")
        self.assertEqual(process_kind("Asam nitrat N2O"), "n2o")

    def test_cement_counts_indirect_and_calcination(self):
        r = self._run("2523 29", [{"process_type": "CaCO3", "quantity_t": 1000}])
        cb = r.cbam
        self.assertAlmostEqual(cb["process_t"], 440.0)
        self.assertEqual(cb["indirect_share_counted"], 1.0)
        a = cb["allocations"][0]
        self.assertTrue(a["indirect_counted"])
        self.assertAlmostEqual(a["see_total"], a["see_dir"] + a["see_indir"], places=4)
        self.assertEqual(cb["embedded_total_t"], cb["embedded_dir_t"] + cb["embedded_indir_t"])

    def test_steel_excludes_indirect(self):
        r = self._run("7208 51 20", [{"process_type": "reduktor kokas", "quantity_t": 100, "carbon_fraction": 0.9}])
        cb = r.cbam
        self.assertAlmostEqual(cb["process_t"], 100 * 0.9 * 44 / 12, places=3)
        a = cb["allocations"][0]
        self.assertFalse(a["indirect_counted"])
        self.assertGreater(a["see_indir"], 0)
        self.assertAlmostEqual(a["see_total"], a["see_dir"], places=5)
        self.assertEqual(cb["embedded_total_t"], cb["embedded_dir_t"])
        self.assertTrue(any("tidak dijumlahkan" in w for w in cb["warnings"]))

    def test_gas_by_sector(self):
        # PFC dihitung untuk aluminium, N2O tidak (bukan pupuk)
        items = [{"process_type": "CF4", "quantity_t": 0.01}, {"process_type": "N2O", "quantity_t": 1}]
        cb = self._run("7601 10", items).cbam
        self.assertAlmostEqual(cb["process_t"], 0.01 * 6630, places=3)
        self.assertTrue(any(o["key"] == "proses_n2o" for o in cb["outside"]))
        cb = self._run("3102 10", items).cbam
        self.assertAlmostEqual(cb["process_t"], 265.0, places=3)
        self.assertTrue(any(o["key"] == "proses_cf4" for o in cb["outside"]))

    def test_palm_unchanged(self):
        r = self._run("1511 10", [])
        a = r.cbam["allocations"][0]
        self.assertTrue(a["indirect_counted"])
        self.assertEqual(r.cbam["process_t"], 0.0)

    def test_non_palm_production_requirement(self):
        docs = [doc(2, "produksi", [{"hrc_t": 1000}])]
        prod = next(x for x in requirements(docs, palm=False) if x["code"] == "produksi")
        self.assertEqual([s["key"] for s in prod["items"]], ["_products"])
        self.assertEqual(prod["state"], "complete")
        prod = next(x for x in requirements(docs) if x["code"] == "produksi")
        self.assertIn("ffb_processed_t", [s["key"] for s in prod["items"]])


if __name__ == "__main__":
    unittest.main()


class TestCertificates(unittest.TestCase):
    """1 sertifikat CBAM = 1 t CO2e (Pasal 3 angka 24); Pasal 6(2)(c), 9, 21, 22, 31 Reg. 2023/956."""

    def _cb(self, year, price=None, share=None, paid=None):
        docs = [doc(1, "listrik", [{"kwh_purchased": 0}]), doc(2, "produksi", [{"prd_t": 1000}]),
                doc(3, "proses", [{"process_type": "CaCO3", "quantity_t": 20000}])]  # 8.800 t CO2
        act = build_activity(docs, [ProductSpec("PRD", "Klinker", D(1), "2523 10 00")], F,
                             excluded={"lahan": "x", "pupuk": "x", "pome": "x"})
        act.cbam_info = {"year": year, "certificate": {"price_eur": price, "obligation_share": share}}
        if paid:
            act.cbam_info["carbon_price"] = {"status": "paid", "entries": [
                {"country": "ID", "instrument": "pajak", "currency": "EUR", "price_per_t": paid, "covered_t": 100}]}
        return calculate(act, F, "AR5", "mass").cbam["certificates"]

    def test_one_certificate_per_tonne(self):
        c = self._cb(2034, price=80)
        self.assertEqual(c["gross"], 8800)
        self.assertEqual(c["net"], 8800)
        self.assertEqual(c["per_product"][0]["certificates_per_t"], 8.8)
        self.assertEqual(c["cost_eur"], 704000.0)
        self.assertTrue(c["mandatory"])
        self.assertEqual(c["quarterly_min"][3], 7040)  # 80 % (Pasal 22(2))

    def test_free_allocation_and_price_reduction(self):
        c = self._cb(2026, price=80, paid=40)          # 2,5 % → 220; pengurangan 100 × 40 / 80 = 50
        self.assertEqual(c["adjusted"], 220)
        self.assertEqual(c["price_reduction"], 50.0)
        self.assertEqual(c["net"], 170)

    def test_transitional_period(self):
        c = self._cb(2025)
        self.assertEqual(c["net"], 0)
        self.assertTrue(any("transisi" in n for n in c["notes"]))


class TestScopeAndSpecialSectors(unittest.TestCase):
    def _cb(self, cn):
        docs = [doc(1, "listrik", [{"kwh_purchased": 100000}]), doc(2, "produksi", [{"prd_t": 1000}])]
        act = build_activity(docs, [ProductSpec("PRD", "Produk", D(1), cn)], F,
                             excluded={"lahan": "x", "pupuk": "x", "pome": "x"})
        return calculate(act, F, "AR5", "mass").cbam

    def test_detect_electricity_hydrogen(self):
        self.assertEqual(product_sector("2716 00 00"), "listrik")
        self.assertEqual(product_sector("2804 10 00"), "hidrogen")

    def test_palm_is_simulation(self):
        cb = self._cb("1511 10")
        self.assertEqual(cb["scope"]["status"], "simulation")
        self.assertFalse(cb["allocations"][0]["annex_i"])

    def test_hydrogen_mandatory_without_indirect(self):
        cb = self._cb("2804 10 00")
        self.assertEqual(cb["scope"]["status"], "mandatory")
        a = cb["allocations"][0]
        self.assertFalse(a["indirect_counted"])
        self.assertAlmostEqual(a["see_total"], a["see_dir"], places=5)

    def test_electricity_unit_and_note(self):
        cb = self._cb("2716 00 00")
        a = cb["allocations"][0]
        self.assertEqual(a["unit"], "MWh")
        self.assertFalse(a["indirect_counted"])
        self.assertTrue(any("Annex IV titik 5" in w for w in cb["warnings"]))


class TestNonPalmProduction(unittest.TestCase):
    """Dokumen produksi sektor Annex I: beberapa produk dalam satu dokumen, tanpa field TBS sawit."""
    TEXT = ("PT BAJA UJI NUSANTARA\nLAPORAN PRODUKSI PABRIK BAJA MARET 2026\n"
            "Produksi Hot rolled coil (HRC)  : 10.000 ton\nProduksi Wire rod (WR)  : 3.500 ton\n"
            "Kapasitas terpasang  : 1.200.000 ton/tahun\n")

    def test_reads_every_product_and_ignores_palm_fields(self):
        from app.core.extraction import extract, layout_from_text
        res = extract(layout_from_text(self.TEXT), "produksi", [("HRC", "Hot rolled coil"), ("WR", "Wire rod")])
        rows = [{k: v.value for k, v in it.items()} for it in res.items]
        self.assertEqual(rows, [{"product_code": "HRC", "product_t": "10000"}, {"product_code": "WR", "product_t": "3500"}])

    def test_validation_does_not_require_ffb_for_non_palm_rows(self):
        from app.core.validation import validate_document
        ok = validate_document("produksi", [{"product_code": "HRC", "product_t": 10000}, {"product_code": "WR", "product_t": 3500}], {}, {})
        self.assertEqual(ok, [])
        palm = validate_document("produksi", [{"cpo_t": 2000, "pko_t": 200}], {}, {})
        self.assertIn("FIELD_MISSING", [i.code for i in palm])


class TestSectorDocuments(unittest.TestCase):
    """Dokumen sintetis enam sektor (tests/bench/cbam_docs.py) terbaca sesuai kunci jawabannya."""

    def test_electricity_output_in_mwh(self):
        from app.core.extraction import extract, layout_from_text
        text = ("PT PEMBANGKIT UJI DAYA\nLAPORAN PRODUKSI ENERGI LISTRIK\n"
                "Produksi Energi listrik neto (LISTRIK)  : 300.000 MWh\nKapasitas terpasang  : 2 x 330 MW\n")
        it = extract(layout_from_text(text), "produksi", [("LISTRIK", "Energi listrik neto")]).items[0]
        self.assertEqual((it["product_t"].value, it["product_t"].unit), ("300000", "MWh"))

    def test_mass_balance_fuels_are_carbon_sources(self):
        self.assertEqual(process_kind("Gas alam umpan + bahan bakar"), "karbon")
        self.assertEqual(process_kind("Batubara sub-bituminus"), "karbon")

    def test_all_sector_documents_read_correctly(self):
        import tempfile
        from pathlib import Path
        from app.core.extraction import extract
        from app.services.pipeline import build_layout
        from tests.bench.cbam_docs import SETS, to_pdf_official
        products = {"baja": [("HRC", "Hot rolled coil"), ("WR", "Wire rod")], "semen": [("KLINKER", "Klinker")],
                    "aluminium": [("INGOT", "Aluminium ingot")], "pupuk": [("AN", "Amonium nitrat")],
                    "hidrogen": [("H2", "Hidrogen")], "listrik": [("LISTRIK", "Energi listrik neto")]}
        with tempfile.TemporaryDirectory() as tmp:
            for sector, fn in SETS.items():
                for name, spec in fn():
                    p = Path(tmp) / name
                    to_pdf_official(spec, p)
                    res = extract(build_layout(p), spec.type, products[sector])
                    for i, truth in enumerate(spec.truth):
                        got = {k: v.value for k, v in res.items[i].items()}
                        for k, v in truth.items():
                            if k == "billing_month":
                                continue
                            with self.subTest(doc=name, item=i, field=k):
                                if isinstance(v, (int, float)):
                                    self.assertAlmostEqual(float(got[k]), v, places=4)
                                else:
                                    self.assertEqual(str(got[k]).lower(), str(v).lower())
