"""Tes regresi pembacaan dokumen, klasifikasi menurut isi, dan perhitungan batas CBAM.

Benchmark lengkap (ratusan dokumen, termasuk foto/scan): `python -m tests.bench.run_bench` — lihat tests/bench.
"""
import importlib.util
import random
import tempfile
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path

from app.core.aggregation import DocInput, ProductSpec, build_activity, outside_installation
from app.core.catalog import DEFAULT_FACTORS, fuel_factor_code
from app.core.engine import ActivityData, CalculationError, FuelEntry, MaterialEntry, ProductInput, calculate
from app.core.extraction import classify_ranked, extract, layout_title, number_style, parse_number
from app.core.layout import build_layout, layout_from_text
from app.core.validation import validate_period

FACTORS = {f.code: f.value for f in DEFAULT_FACTORS}
HAS_BENCH_DEPS = all(importlib.util.find_spec(m) for m in ("fpdf", "xlwt"))


def items(text: str, code: str) -> list[dict]:
    return [{k: f.value for k, f in it.items()} for it in extract(layout_from_text(text), code).items]


class TestNumbers(unittest.TestCase):
    def test_style_from_unambiguous_numbers(self):
        self.assertEqual(number_style("Total Rp 215,280,000 qty 16,000"), "en")
        self.assertEqual(number_style("pH 4,2 dan 7,8"), "id")
        self.assertEqual(number_style("Total 1.090.180 kg"), "id")

    def test_style_falls_back_to_language(self):
        self.assertEqual(number_style("Neraca limbah: jumlah oli bekas dan majun dari pabrik 10,339 ton"), "id")

    def test_ambiguous_three_decimals_follow_style(self):
        self.assertEqual(parse_number("10,339", "id"), Decimal("10.339"))
        self.assertEqual(parse_number("10,339", "en"), Decimal("10339"))
        self.assertEqual(parse_number("2.198", "en"), Decimal("2.198"))
        self.assertEqual(parse_number("2.198", "id"), Decimal("2198"))

    def test_quantity_after_month_name_is_not_a_year(self):
        rows = items("Bulan   Volume pengambilan air (m3)   Sumber\nJanuari   11.046   Sumur bor\nFebruari   18.441   Sumur bor", "air")
        self.assertEqual([r["water_m3"] for r in rows], ["11046", "18441"])

    def test_three_decimal_tonnes_in_indonesian_table(self):
        rows = items("NERACA LIMBAH B3\nJenis Limbah   Jumlah (ton)   Pengelolaan\nOli Bekas   10,339   Insinerasi\n"
                     "Fly Ash   2,198   Landfill", "b3")
        self.assertEqual([r["mass_t"] for r in rows], ["10.339", "2.198"])


class TestExtractionGuards(unittest.TestCase):
    def test_per_sak_is_a_rate_not_the_quantity(self):
        rows = items("SURAT PENGANTAR BARANG\nNama Barang : Pupuk Urea Pusri\nJumlah : 320 sak\n"
                     "Kemasan 50 kg per sak.", "pupuk")
        self.assertEqual(rows[0]["mass_kg"], "16000")

    def test_transport_total_row_is_not_fuel_litres(self):
        text = ("RESI JASA ANGKUT\nRute : PKS Sei Rimba - Dumai (215 km)\n"
                "Rit   No. SJ   Netto (Kg)   Jumlah (Rp)\n1   SJ-1   30.090   8.575.650\n2   SJ-2   29.910   8.524.350\n"
                "TOTAL   60.000   17.100.000")
        rows = items(text, "transport")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all("volume_l" not in r for r in rows), rows)
        self.assertEqual([r["load_t"] for r in rows], ["30.09", "29.91"])

    def test_label_value_block_is_not_a_table(self):
        rows = items("LAPORAN KONSUMSI BBM ARMADA ANGKUTAN\nModa   Truk\nJenis BBM   Biosolar B40\n"
                     "Konsumsi BBM   3.150 liter\nJarak tempuh total   9.450 km", "transport")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["volume_l"], "3150")
        self.assertIn("Biosolar", rows[0]["fuel_type"])

    def test_row_fertilizer_type_from_row_text(self):
        rows = items("DELIVERY NOTE - FERTILIZER\nProduct   Quantity   UoM   Amount (IDR)\nUrea      25   MT   197,500,000\n"
                     "MOP       40   MT   316,000,000", "pupuk")
        self.assertEqual([(r["fertilizer_type"], r["mass_kg"], r["n_content_pct"]) for r in rows],
                         [("Urea", "25000", "46"), ("MOP", "40000", "0")])


class TestClassification(unittest.TestCase):
    BBM = ("FAKTUR PENJUALAN BBM\nNo. Faktur : INV/BBM/2026/01/0087\nUraian   Qty (Liter)   Harga Satuan (Rp)\n"
           "Biosolar B40   16.000   13.450\nKeperluan : Genset PKS")

    def test_content_beats_misleading_filename(self):
        lay = layout_from_text(self.BBM)
        ranked = classify_ranked(lay.text, "Tagihan_Listrik_PLN_Januari.pdf", layout_title(lay))
        self.assertEqual(ranked[0][0], "bbm")

    def test_unrelated_document_is_left_unclassified(self):
        text = ("UNDANGAN RAPAT KOORDINASI\nDengan hormat, bersama ini kami mengundang Bapak/Ibu untuk menghadiri rapat "
                "evaluasi kinerja triwulan dan rencana kerja tahun depan.")
        self.assertEqual(classify_ranked(text, "Faktur_Solar.pdf"), [])

    def test_unreadable_document_falls_back_to_filename(self):
        ranked = classify_ranked("", "Tagihan_Listrik_PLN.jpg")
        self.assertEqual(ranked[0][0], "listrik")
        self.assertLess(ranked[0][1], 0.5)

    def test_fleet_fuel_is_transport(self):
        text = "LAPORAN KONSUMSI BBM ARMADA ANGKUTAN\nModa: Truk\nJenis BBM: Biosolar B40\nKonsumsi BBM: 2.400 liter"
        lay = layout_from_text(text)
        self.assertEqual(classify_ranked(text, "dokumen.pdf")[0][0], "transport")
        self.assertEqual(classify_ranked(text, "dokumen.pdf", layout_title(lay))[0][0], "transport")


class TestReaders(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_xlsx_formula_without_cached_value(self):
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.append(["Bulan", "Pemakaian (kWh)"])
        ws.append(["Januari 2026", 1000])
        ws.append(["Februari 2026", 2500])
        ws.append(["Total", "=SUM(B2:B3)"])
        ws.append(["Rata-rata", "=B4/2"])
        path = self.tmp / "rekap.xlsx"
        wb.save(path)  # openpyxl tidak menyimpan hasil rumus
        text = build_layout(path).text
        self.assertIn("3500", text)
        self.assertIn("1750", text)

    def test_xls_legacy_excel(self):
        if not importlib.util.find_spec("xlwt"):
            self.skipTest("xlwt (requirements-dev) tidak terpasang")
        import xlwt

        wb = xlwt.Workbook()
        ws = wb.add_sheet("Data")
        for r, row in enumerate([["Jenis BBM", "Volume (L)"], ["Biosolar B40", 12500.0]]):
            for c, v in enumerate(row):
                ws.write(r, c, v)
        path = self.tmp / "bbm.xls"
        wb.save(str(path))
        lay = build_layout(path)
        self.assertEqual(lay.method, "xls")
        self.assertEqual(extract(lay, "bbm").items[0]["volume_l"].value, "12500")

    def test_docx_tab_separates_label_and_value(self):
        body = ('<w:p><w:r><w:t>Volume</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>: 1.250 Liter</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Jenis BBM</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>: Dexlite</w:t></w:r></w:p>')
        path = self.tmp / "nota.docx"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                                            f"<w:body>{body}</w:body></w:document>")
        it = extract(build_layout(path), "bbm").items[0]
        self.assertEqual((it["volume_l"].value, it["fuel_type"].value), ("1250", "Dexlite"))


class TestCbamCalculation(unittest.TestCase):
    """Skenario contoh di docs/Kajian-Perhitungan-KarbonLens-CBAM.pdf (bagian 05)."""

    def activity(self) -> ActivityData:
        return ActivityData(
            fuels=[FuelEntry("Biosolar B40", Decimal(41200)), FuelEntry("Solar", Decimal(3480)),
                   FuelEntry("Biosolar B40", Decimal(22600), mobile=True)],
            electricity_purchased_mwh=Decimal("2424"), n_applied_t=Decimal("1218"), urea_t=Decimal("1800"),
            pome_volume_m3=Decimal(76800), pome_delta_cod_kg_m3=Decimal("47.2"), transport_tkm=Decimal(2700),
            products=[ProductInput("CPO", "CPO", Decimal(26400)), ProductInput("PKO", "PKO", Decimal(2640))],
        )

    def test_matches_study_example(self):
        res = calculate(self.activity(), FACTORS, "AR5", "mass")
        cb = res.cbam
        self.assertEqual(cb["attr_dir_t"], 120)          # (41.200 + 3.480) L × 2,68 ÷ 1000, fraksi bio tidak dinolkan
        self.assertEqual(cb["embedded_indir_t"], 2109)   # 2.424 MWh × 0,870
        self.assertEqual(cb["embedded_total_t"], 2229)
        self.assertEqual(cb["activity_level_t"], 29040)
        self.assertAlmostEqual(cb["allocations"][0]["see_total"], 0.07674, places=5)
        self.assertEqual({o["key"] for o in cb["outside"]}, {"bbm_mobile", "pome", "pupuk_n2o", "pupuk_urea", "transport"})
        self.assertAlmostEqual(float(res.total_t), 28913, delta=1)

    def test_missing_fuel_factor_is_an_error_not_zero(self):
        act = self.activity()
        act.fuels.append(FuelEntry("MFO", Decimal(1000)))
        with self.assertRaises(CalculationError):
            calculate(act, {k: v for k, v in FACTORS.items() if k != "fuel_oil_co2"}, "AR5", "mass")

    def test_fuel_oil_and_lpg_use_their_own_factor(self):
        self.assertEqual(fuel_factor_code("MFO"), "fuel_oil_co2")
        self.assertEqual(fuel_factor_code("LPG 50 kg"), "lpg_co2")
        self.assertEqual(fuel_factor_code("Biosolar B40"), "diesel_co2")
        act = self.activity()
        act.fuels = [FuelEntry("MFO", Decimal(1000))]
        self.assertEqual(calculate(act, FACTORS, "AR5", "mass").cbam["lines"][0]["value_t"], 2.94)

    def test_precursor_without_see_is_flagged(self):
        act = self.activity()
        act.materials = [MaterialEntry("Kapur tohor", Decimal(100), Decimal(0))]
        cb = calculate(act, FACTORS, "AR5", "mass").cbam
        self.assertTrue(any("tanpa SEE" in w for w in cb["warnings"]))

    def test_installation_boundary_from_usage(self):
        self.assertFalse(outside_installation("Genset PKS"))
        self.assertFalse(outside_installation("Boiler pabrik"))
        self.assertFalse(outside_installation(""))                     # kosong → konservatif: ikut dihitung
        self.assertTrue(outside_installation("Dump truck angkut TBS"))
        self.assertTrue(outside_installation("Transportasi"))
        self.assertTrue(outside_installation("Genset kantor afdeling III"))
        self.assertFalse(outside_installation("Genset PKS Kebun Sei Rimba"))


class TestPeriodValidation(unittest.TestCase):
    def test_same_electricity_month_in_two_documents(self):
        rekap = DocInput(1, "listrik", "approved", items=[{"billing_month": "2026-01", "kwh_purchased": 1000,
                                                          "customer_id": "537100982341"},
                                                         {"billing_month": "2026-02", "kwh_purchased": 1000}], name="rekap.xlsx")
        bill = DocInput(2, "listrik", "approved", items=[{"billing_month": "2026-01", "kwh_purchased": 1000,
                                                         "customer_id": "5371 0098 2341"}], name="pln_jan.pdf")
        act = build_activity([rekap, bill], [ProductSpec("CPO", "CPO", Decimal(1))], FACTORS)
        codes = [i.code for i in validate_period([rekap, bill], act, 2026, {})]
        self.assertEqual(codes.count("ELEC_MONTH_DUP"), 1)

    def test_different_meters_same_month_are_fine(self):
        a = DocInput(1, "listrik", "approved", items=[{"billing_month": "2026-01", "kwh_purchased": 1, "customer_id": "111111"}])
        b = DocInput(2, "listrik", "approved", items=[{"billing_month": "2026-01", "kwh_purchased": 1, "customer_id": "222222"}])
        act = build_activity([a, b], [ProductSpec("CPO", "CPO", Decimal(1))], FACTORS)
        self.assertNotIn("ELEC_MONTH_DUP", [i.code for i in validate_period([a, b], act, 2026, {})])


class TestPipelineClassification(unittest.TestCase):
    """Kategori pilihan saat unggah dicek terhadap isi; pilihan eksplisit (ganti kategori) tidak diubah."""

    def setUp(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from app.database import Base
        from app.models import DocumentType

        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        for code, name, builtin in (("bbm", "BBM energi fosil", True), ("listrik", "Energi & listrik", True),
                                    ("izin_ling", "Izin Lingkungan", False)):
            self.db.add(DocumentType(code=code, no=1, name=name, scope="", description="", field_schema=[], builtin=builtin))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def doc(self, type_code=None, conf=None):
        from app.models import Document

        return Document(type_code=type_code, classify_confidence=conf, original_name="Tagihan_Listrik.pdf", fields=[])

    def test_wrong_upload_category_is_moved(self):
        from app.services.pipeline import classify_document

        d = self.doc("listrik")
        note = classify_document(self.db, d, layout_from_text(TestClassification.BBM), None)
        self.assertEqual(d.type_code, "bbm")
        self.assertIn("dipindahkan otomatis", note)

    def test_explicit_choice_is_kept(self):
        from app.services.pipeline import classify_document

        d = self.doc("listrik", 1.0)
        self.assertIsNone(classify_document(self.db, d, layout_from_text(TestClassification.BBM), "listrik"))
        self.assertEqual(d.type_code, "listrik")

    def test_supporting_document_by_title(self):
        from app.services.pipeline import classify_document

        d = self.doc()
        text = "KEPUTUSAN BUPATI PELALAWAN\nTENTANG IZIN LINGKUNGAN KEGIATAN PABRIK KELAPA SAWIT\nMenimbang: ..."
        classify_document(self.db, d, layout_from_text(text), None)
        self.assertEqual(d.type_code, "izin_ling")


@unittest.skipUnless(HAS_BENCH_DEPS, "pasang requirements-dev.txt untuk benchmark")
class TestBenchmarkSmoke(unittest.TestCase):
    """Sampel benchmark non-OCR (cepat). Benchmark penuh: python -m tests.bench.run_bench"""

    def test_accuracy_on_sample(self):
        from tests.bench.run_bench import make_cases, run_case

        out = tempfile.mkdtemp()
        cases = make_cases(1, ["pdf", "xlsx", "csv", "docx"], None, offset=900)
        random.Random(7).shuffle(cases)
        res = [run_case(c, out) for c in cases[:60]]
        cls = sum(r["pred"] == r["truth_type"] for r in res) / len(res)
        ok = sum(r["correct"] for r in res)
        total = sum(r["total"] + r["spurious"] for r in res)
        self.assertGreaterEqual(cls, 0.95)
        self.assertGreaterEqual(ok / total, 0.95)


if __name__ == "__main__":
    unittest.main()


class TestSupplyAndOcrFixes(unittest.TestCase):
    """Kasus nyata: dokumen pasokan TBS, NPWP di kop surat, superskrip m³, judul kolom bersatuan, salah baca OCR."""

    def test_npwp_does_not_flip_number_style(self):
        from app.core.extraction import number_style
        txt = "NPWP 01.234.567.8-215.000\nBerita acara serah terima limbah dari pihak pertama kepada pihak kedua\nOli bekas 1.506"
        self.assertEqual(number_style(txt), "id")

    def test_supply_pivot_sums_per_supplier(self):
        from app.core.extraction import extract
        from app.core.layout import DocLayout, grid_page
        rows = [["Daftar Pasokan TBS per Pemasok 2025 (Ton)"], [],
                ["Bulan", "Kebun Inti", "Koperasi Tani Makmur", "KUD Harapan Baru", "TBS Diolah PKS (Ton)"],
                ["Januari 2025", "100", "50", "25", "175"], ["Februari 2025", "200", "60", "40", "300"]]
        res = extract(DocLayout([grid_page(rows, 0)], "xlsx"), "material")
        got = {it["supplier"].value: it["quantity_t"].value for it in res.items}
        self.assertEqual(got, {"Kebun Inti": "300", "Koperasi Tani Makmur": "110", "KUD Harapan Baru": "65"})

    def test_supplier_master_is_evidence_without_numbers(self):
        from app.core.extraction import classify_ranked, extract
        from app.core.layout import DocLayout, grid_page
        rows = [["ID_Pemasok", "Nama_Pemasok", "Luas_Kebun_Ha", "Status_ISPO", "No_Sertifikat_RSPO", "No_STDB"],
                ["PMS-001", "Koperasi Tani Makmur", "1280", "Bersertifikat", "-", "STDB-1"],
                ["PMS-002", "KUD Harapan Baru", "960", "Belum", "-", "STDB-2"]]
        lay = DocLayout([grid_page(rows, 0)], "csv")
        self.assertEqual(classify_ranked(lay.text, "data.csv", "\n".join(" ".join(r) for r in rows[:3]))[0][0], "material")
        res = extract(lay, "material")
        self.assertEqual((res.mode, res.items), ("bukti", []))

    def test_tbs_is_not_a_cbam_precursor(self):
        from decimal import Decimal
        from app.core.engine import MaterialEntry, precursor_plan
        rows, _ = precursor_plan([MaterialEntry("TBS (tandan buah segar)", Decimal(100), Decimal(0), "", "", None, None)])
        self.assertEqual(rows[0]["status"], "excluded")

    def test_ocr_acronym_and_reread_rules(self):
        from app.core.layout import Word
        from app.core.ocr import _better, _fix_acronym
        self.assertEqual(_fix_acronym("COC"), "COD")
        self.assertEqual(_fix_acronym("DAN"), "DAN")
        w = lambda t, c: Word(t, 0, 0, 10, 10, c)
        self.assertTrue(_better(w("82,00", 0.96), w("482,00", 0.9)))
        self.assertTrue(_better(w("1289.9", 0.7), w("289.9", 0.65)))
        self.assertFalse(_better(w("4188", 0.95), w("4188 kg", 0.9)))
