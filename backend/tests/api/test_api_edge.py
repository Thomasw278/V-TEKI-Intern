"""Masukan aneh, berkas rusak, dan permintaan bersamaan: jawabannya harus 4xx yang jelas, bukan 500."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from conftest import register_payload


def _stored(op) -> set[str]:
    from app.config import get_settings

    root = Path(get_settings().storage_dir) / str(op.company_id)
    return {p.name for p in root.rglob("*") if p.is_file()} if root.exists() else set()


@pytest.mark.parametrize("patch", [
    {"company": {"name": ""}}, {"company": {"name": "A" * 201}}, {"company": {"name": "     "}}, {"first_year": 1999}, {"products": []},
    {"account": {"name": "Op", "email": "bukan-email", "password": "cukup-panjang"}},
    {"account": {"name": "Op", "email": "a@example.com", "password": "pendek"}},
    {"account": {"name": "   ", "email": "a@example.com", "password": "cukup-panjang"}},
    {"products": [{"code": "HRC", "name": "Coil", "price_per_kg": "NaN"}]},
    {"products": [{"code": "<b>", "name": "Coil"}]},
])
def test_invalid_registration_is_422(client, patch):
    assert client.post("/api/auth/register", json={**register_payload(), **patch}).status_code == 422


def test_names_are_trimmed(make_company):
    assert make_company(name="  PT Rapi  ").get("/api/company").json()["name"] == "PT Rapi"


def test_special_characters_are_stored_verbatim(make_company):
    name = "PT 🌱 <script>alert(1)</script> '; DROP TABLE users; --"
    op = make_company(name=name)
    assert op.get("/api/company").json()["name"] == name
    assert op.get(f"/api/periods/{op.period_id}/documents", params={"type_code": "' OR 1=1 --"}).json() == []


@pytest.mark.mysql  # SQLite tidak membatasi ukuran kolom
def test_out_of_range_numbers_are_4xx(client, make_company, make_reviewer):
    op = make_company()
    adm = make_reviewer(op)
    huge = register_payload(products=[{"code": "HRC", "name": "Coil", "price_per_kg": "1e15"}])
    assert client.post("/api/auth/register", json=huge).status_code == 422
    assert client.post("/api/auth/register", json=register_payload(address="x" * 70_000)).status_code == 422
    assert op.post("/api/company/facilities", json={"name": "Kebun", "type": "kebun", "area_ha": "1e15"}).status_code == 422
    fid = adm.get("/api/factors").json()[0]["id"]
    assert adm.put(f"/api/factors/{fid}", json={"value": "1e20", "source": "uji"}).status_code == 422
    doc = op.upload(("s.csv", b"No,Volume_L\n1,5000\n", "text/csv"), type_code="bbm").json()[0]["id"]
    assert op.post(f"/api/documents/{doc}/fields", json={"key": "volume_l", "value": "9" * 20, "item": 3}).status_code == 422


def test_server_error_keeps_cors_header(client):
    """Tanpa header CORS, browser menyembunyikan jawaban dan pengguna melihat 'server tidak terhubung'."""
    data = register_payload()
    with ThreadPoolExecutor(6) as ex:
        rs = list(ex.map(lambda _: client.post("/api/auth/register", json=data, headers={"Origin": "http://localhost:3000"}), range(6)))
    assert sorted(r.status_code for r in rs) == [201, 409, 409, 409, 409, 409]
    assert all(r.headers.get("access-control-allow-origin") for r in rs)


def test_simultaneous_identical_uploads(make_company):
    op = make_company()
    with ThreadPoolExecutor(5) as ex:
        codes = sorted(r.status_code for r in ex.map(lambda _: op.upload(("a.csv", b"sama persis", "text/csv")), range(5)))
    assert codes[0] == 201
    assert all(c in (201, 409) for c in codes), codes
    assert len(op.documents()) == 1
    assert len(_stored(op)) == 1


@pytest.mark.mysql  # SQLite tidak mengunci per baris
def test_uploads_while_documents_are_being_read_do_not_deadlock(make_company):
    op = make_company()

    def send(i: int) -> int:
        return op.upload((f"solar-{i}.csv", f"No,Volume_L,Jenis BBM\n1,{1000 + i},Solar\n".encode(), "text/csv")).status_code

    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(send, range(48)))
    docs = op.documents()
    assert set(codes) == {201} and len(docs) == 48
    assert {d["status"] for d in docs} == {"needs_review"}


def test_rejected_batch_leaves_no_files_behind(make_company):
    op = make_company()
    assert op.upload(("baik.csv", b"a,b\n1,2\n", "text/csv"), ("virus.exe", b"MZ", "application/x-msdownload")).status_code == 415
    assert op.documents() == []
    assert _stored(op) == set()


def test_path_traversal_in_filename(make_company):
    op = make_company()
    assert op.upload(("../../../evil.csv", b"No,Volume_L\n1,5000\n", "text/csv"), type_code="bbm").status_code == 201
    stored = _stored(op)
    assert len(stored) == 1
    assert next(iter(stored)).endswith("_evil.csv")


@pytest.mark.parametrize(("name", "data"), [("rusak.pdf", b"%PDF-1.4 rusak"), ("palsu.xlsx", b"bukan zip"), ("kosong.csv", b""),
                                            ("rusak.docx", b"PK\x03\x04rusak"), ("biner.txt", bytes(range(256)))])
def test_broken_files_need_review_and_cannot_be_submitted(make_company, name, data):
    op = make_company()
    r = op.upload((name, data, "application/octet-stream"))
    assert r.status_code == 201
    doc = op.get(f"/api/documents/{r.json()[0]['id']}").json()
    assert doc["status"] in ("needs_review", "failed")
    assert doc["error"]
    assert op.post(f"/api/documents/{doc['id']}/validate").status_code == 422


def test_file_over_limit_is_413(make_company, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    assert make_company().upload(("besar.csv", b"1" * (1024 * 1024 + 1), "text/csv")).status_code == 413


@pytest.mark.parametrize("limit", [-5, 0, 99999])
def test_audit_limit_is_clamped(make_company, limit):
    op = make_company()
    r = op.get(f"/api/periods/{op.period_id}/audit", params={"limit": limit})
    assert r.status_code == 200
    assert 1 <= len(r.json()) <= 200


def test_negative_quantity_cannot_be_submitted(make_company):
    op = make_company()
    doc = op.upload(("s.csv", b"No,Volume_L\n1,5000\n", "text/csv"), type_code="bbm").json()[0]["id"]
    f = next(x for x in op.get(f"/api/documents/{doc}").json()["fields"] if x["key"] == "volume_l")
    assert op.patch(f"/api/documents/{doc}/fields/{f['id']}", json={"value": "-5000"}).status_code == 200
    r = op.post(f"/api/documents/{doc}/validate")
    assert r.status_code == 422
    assert "NEGATIVE" in {i["code"] for i in r.json()["detail"]["issues"]}
