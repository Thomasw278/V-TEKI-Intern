"""Alur utama lewat HTTP: unggah → ajukan → setujui → hitung → kunci → verifikasi publik → revisi."""
from __future__ import annotations

import io
import time
import xml.etree.ElementTree as ET
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from .conftest import DOCS_DIR

# Angka acuan dari docs/dokumen-uji-cbam/README.md (AR5, alokasi massa, faktor bawaan)
SECTORS = {
    "baja": ("Besi & baja", [("HRC", "Hot rolled coil", "7208 51 20"), ("WR", "Wire rod", "7213 91 10")], 1.367),
    "semen": ("Semen", [("KLINKER", "Klinker", "2523 10 00")], 0.637),
    "aluminium": ("Aluminium", [("INGOT", "Aluminium ingot", "7601 10 00")], 1.819),
    "pupuk": ("Pupuk", [("AN", "Amonium nitrat", "3102 30 10")], 1.246),
    "hidrogen": ("Hidrogen", [("H2", "Hidrogen", "2804 10 00")], 8.570),
    "listrik": ("Listrik", [("LISTRIK", "Energi listrik neto", "2716 00 00")], 1.077),
}


@pytest.mark.parametrize("sector", SECTORS)
def test_reference_see_per_sector(make_company, sector):
    label, products, expected = SECTORS[sector]
    op = make_company(sector=label, products=[{"code": c, "name": n, "cn_code": cn, "price_per_kg": "1"} for c, n, cn in products])
    files = [(p.name, p.read_bytes(), "application/pdf") for p in sorted((DOCS_DIR / sector).glob("*.pdf"))]
    assert len(files) == 5
    assert op.upload(*files).status_code == 201
    for d in op.documents():
        r = op.post(f"/api/documents/{d['id']}/validate")
        assert r.status_code == 200, (d["original_name"], r.text)
    r = op.post(f"/api/periods/{op.period_id}/calculate", json={"gwp_set": "AR5", "allocation_method": "mass"})
    assert r.status_code == 200, r.text
    for alloc in r.json()["cbam"]["allocations"]:
        assert alloc["see_total"] == pytest.approx(expected, abs=0.0011), alloc["code"]


def test_lock_verify_and_revision(client, steel_ready):
    op, adm, calc = steel_ready
    pid = op.period_id
    assert calc["total_t"] == pytest.approx(21534.7, abs=0.1)  # docs/Workflow Skenario Aplikasi.pdf, skenario 1
    assert all(adm.gates(pid).values())
    assert adm.post(f"/api/periods/{pid}/lock").status_code == 200

    # terkunci: tidak ada jalan untuk mengubah data
    doc = op.documents()[0]["id"]
    assert op.upload(("baru.csv", b"a,b\n1,2\n", "text/csv")).status_code == 409
    assert op.delete(f"/api/documents/{doc}").status_code == 409
    assert op.post(f"/api/documents/{doc}/reprocess").status_code == 409
    assert op.post(f"/api/periods/{pid}/calculate", json={}).status_code == 409
    assert adm.post(f"/api/documents/{doc}/reject", json={"reason": "terlambat"}).status_code == 409

    code = op.get(f"/api/periods/{pid}/statement").json()["code"]
    pub = client.get(f"/api/public/statements/{code.lower()}")
    assert (pub.status_code, pub.json()["status"]) == (200, "valid")
    assert pub.json()["total_t"] == pytest.approx(calc["total_t"], abs=0.01)

    assert adm.post(f"/api/periods/{pid}/reopen").json()["version"] == 2
    assert client.get(f"/api/public/statements/{code}").json()["status"] == "superseded"


def test_exports_match_calculation(steel_ready):
    op, _, calc = steel_ready
    x = op.get(f"/api/periods/{op.period_id}/export.xml")
    assert x.status_code == 200
    assert Decimal(ET.fromstring(x.content).findtext("InstallationTotals/EmbeddedTotal")) == Decimal(str(calc["cbam"]["embedded_total_t"]))
    wb = load_workbook(io.BytesIO(op.get(f"/api/periods/{op.period_id}/export.xlsx").content))
    values = [c for ws in wb for row in ws.iter_rows(values_only=True) for c in row if isinstance(c, (int, float))]
    assert any(abs(v - calc["total_t"]) < 1 for v in values)


def test_return_fix_and_resubmit(make_company, make_reviewer):
    op = make_company()
    adm = make_reviewer(op)
    doc = op.upload(("solar.csv", b"No,Volume_L,Jenis BBM\n1,5000,Solar\n", "text/csv"), type_code="bbm").json()[0]["id"]
    assert adm.post(f"/api/documents/{doc}/approve").status_code == 409  # belum diajukan
    fields = {f["key"]: f for f in op.get(f"/api/documents/{doc}").json()["fields"]}
    if "fuel_type" not in fields:
        assert op.post(f"/api/documents/{doc}/fields", json={"key": "fuel_type", "value": "Solar"}).status_code == 201
    assert op.post(f"/api/documents/{doc}/validate").json()["status"] == "validated"
    assert adm.post(f"/api/documents/{doc}/reject", json={"reason": "Volume tidak sesuai faktur"}).json()["status"] == "rejected"
    r = op.patch(f"/api/documents/{doc}/fields/{fields['volume_l']['id']}", json={"value": "5.200"})
    assert r.json()["status"] == "needs_review"
    assert {f["key"]: f["value_text"] for f in r.json()["fields"]}["volume_l"] == "5200"
    assert op.post(f"/api/documents/{doc}/validate").status_code == 200
    assert adm.post(f"/api/documents/{doc}/approve").json()["status"] == "approved"


# ---------------------------------------------------------------- penguncian tidak boleh memakai angka lama
@pytest.mark.parametrize("change", ["edit_product", "add_product", "delete_product", "gwp", "allocation"])
def test_parameter_change_makes_calculation_stale(steel_ready, change):
    op, adm, _ = steel_ready
    time.sleep(1.1)  # lewati detik kalkulasi; presisi waktunya diuji terpisah di test_change_in_same_second_as_calculation
    hrc = next(p for p in op.get("/api/company/products").json() if p["code"] == "HRC")
    company = op.get("/api/company").json()
    if change == "edit_product":
        r = op.put(f"/api/company/products/{hrc['id']}", json={**hrc, "price_per_kg": "1"})
    elif change == "add_product":
        r = op.post("/api/company/products", json={"code": "PLATE", "name": "Plate", "price_per_kg": "1"})
    elif change == "delete_product":
        r = op.delete(f"/api/company/products/{hrc['id']}")
    else:
        r = op.put("/api/company", json={**company, **({"gwp_set": "AR6"} if change == "gwp" else {"allocation_method": "economic"})})
    assert r.status_code < 300, r.text
    assert op.get(f"/api/periods/{op.period_id}/calculation").json()["stale"] is True
    assert adm.gates(op.period_id)["fresh"] is False
    assert adm.post(f"/api/periods/{op.period_id}/lock").status_code == 409


@pytest.mark.mysql
@pytest.mark.xfail(strict=True, reason="Temuan: DATETIME MySQL berpresisi detik, perubahan di detik yang sama tidak terdeteksi")
def test_change_in_same_second_as_calculation(steel_ready):
    op, _, _ = steel_ready
    time.sleep(1 - time.time() % 1 + 0.02)  # awal detik baru: kalkulasi dan perubahan pasti sedetik
    assert op.post(f"/api/periods/{op.period_id}/calculate", json={}).status_code == 200
    assert op.post("/api/company/products", json={"code": "PLATE", "name": "Plate", "price_per_kg": "1"}).status_code == 201
    assert op.get(f"/api/periods/{op.period_id}/calculation").json()["stale"] is True


def test_contact_detail_change_keeps_calculation_fresh(steel_ready):
    op, adm, _ = steel_ready
    assert op.put("/api/company", json={**op.get("/api/company").json(), "phone": "0254 1"}).status_code == 200
    assert adm.gates(op.period_id)["fresh"] is True


@pytest.mark.parametrize("status", ["uploaded", "processing"])
def test_cannot_lock_while_a_document_is_being_read(steel_ready, status):
    from app.database import SessionLocal
    from app.models import Document

    op, adm, _ = steel_ready
    with SessionLocal() as db:  # pembacaan latar belum selesai
        db.add(Document(company_id=op.company_id, period_id=op.period_id, original_name="lambat.pdf", stored_path="x",
                        size_bytes=1, sha256="f" * 64, status=status))
        db.commit()
    assert adm.gates(op.period_id)["reviewed"] is False
    assert adm.post(f"/api/periods/{op.period_id}/lock").status_code == 409


@pytest.mark.xfail(strict=True, reason="Temuan, perlu keputusan produk: 1 dari 12 bulan listrik cukup untuk mengunci periode")
def test_cannot_lock_with_one_month_of_electricity(steel_ready):
    op, adm, _ = steel_ready
    assert "ELEC_MONTHS" in {i["code"] for i in adm.get(f"/api/periods/{op.period_id}/issues").json()}
    assert adm.post(f"/api/periods/{op.period_id}/lock").status_code == 409
