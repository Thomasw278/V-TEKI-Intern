"""Uji terima TC-01 s.d. TC-10 pada matriks keterlacakan (Lampiran F/M), satu tes atau lebih per test case.

Nama tes memuat nomor TC supaya hasil pytest bisa dilacak langsung ke requirement.
"""
from __future__ import annotations

import io
import random
import shutil
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from openpyxl import load_workbook

from conftest import PASSWORD, Account, register_payload

REASON = "Pabrik tidak memakai bahan bakar fosil sama sekali"


def _login(client, email: str):
    return client.post("/api/auth/login", json={"email": email, "password": PASSWORD})


def _audit(superadmin: Account, **params) -> list[dict]:
    return superadmin.get("/api/superadmin/audit", params={"limit": 500, **params}).json()


# ------------------------------------------------------------------ TC-01 / FR-01
def test_tc01_register_cli_superadmin_and_assigned_admin(client, make_company, capsys):
    from app import cli

    op = make_company(name="PT TC01")
    assert _login(client, op.user["email"]).json()["user"]["role"] == "company"

    email = f"su-{uuid.uuid4().hex[:8]}@example.com"
    cli.main(["create-superadmin", "--email", email, "--name", "Super CLI", "--password", PASSWORD])
    su = Account(client, _login(client, email).json())
    assert su.user["role"] == "superadmin"

    adm_email = f"adm-{uuid.uuid4().hex[:8]}@example.com"
    r = su.post("/api/superadmin/admins", json={"email": adm_email, "name": "Peninjau", "password": PASSWORD})
    assert r.status_code == 201
    assert su.post(f"/api/superadmin/admins/{r.json()['id']}/companies/{op.company_id}").status_code == 200
    adm = Account(client, _login(client, adm_email).json(), company_id=op.company_id)
    assert adm.user["role"] == "admin"
    assert adm.get(f"/api/periods/{op.period_id}/documents").status_code == 200

    # CLI tidak punya perintah membuat admin, dan menolak menyentuh akun admin
    with pytest.raises(SystemExit) as e:
        cli.main(["create-admin", "--email", "x@example.com", "--name", "X", "--password", PASSWORD])
    assert e.value.code != 0
    with pytest.raises(SystemExit):
        cli.main(["set-password", "--email", adm_email, "--password", "Sandi-Lain-999"])
    assert "admin" in capsys.readouterr().err
    assert _login(client, adm_email).status_code == 200  # sandi admin tidak berubah


# ------------------------------------------------------------------ TC-02 / FR-02
FORMATS = ["pdf", "scan", "photo", "photo_exif", "heic", "xlsx", "xls", "csv", "docx", "txt"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_tc02_upload_each_format_with_misleading_name(make_company, tmp_path, fmt):
    from tests.bench import run_bench as rb

    if fmt in rb.OCR_FORMATS and not shutil.which("tesseract"):
        pytest.skip("butuh Tesseract di PATH")
    # satu jenis dokumen berbeda untuk setiap format, supaya 10 format juga mencakup 10 kategori
    by_type = {}
    for i, tmpl in enumerate(rb.TEMPLATES):
        spec = tmpl(random.Random(i))
        if spec.type and any(isinstance(v, (int, float)) for it in spec.truth for v in it.values()):
            by_type.setdefault(spec.type, spec)
    types = sorted(by_type)
    spec = by_type[types[FORMATS.index(fmt) % len(types)]]
    path = Path(tmp_path) / f"dok{rb.FORMATS[fmt]}"
    rb.render(spec, fmt, path, random.Random(7))

    op = make_company(name="PT Sawit Uji", sector="Kelapa sawit",
                      products=[{"code": "CPO", "name": "Minyak sawit mentah", "cn_code": "1511 10 90", "price_per_kg": "12000"}])
    r = op.upload((rb.MISLEADING[spec.type] + rb.FORMATS[fmt], path.read_bytes(), "application/octet-stream"))
    assert r.status_code == 201, r.text
    doc = op.get(f"/api/documents/{r.json()[0]['id']}").json()
    assert doc["type_code"] == spec.type, doc["original_name"]
    items: dict[int, dict] = {}
    for f in doc["fields"]:
        items.setdefault(f["item"], {})[f["key"]] = f["value_text"]
    truth = [{k: v for k, v in it.items() if isinstance(v, (int, float))} for it in spec.truth]
    correct, total, _, errs = rb.score_items(truth, [items[i] for i in sorted(items)])
    assert (correct, total) == (total, total), errs


# ------------------------------------------------------------------ TC-03 / FR-03
def test_tc03_correct_field_submit_and_audit(make_company, superadmin):
    op = make_company()
    doc = op.upload(("solar.csv", b"No,Volume_L,Jenis BBM\n1,5000,Solar\n", "text/csv"), type_code="bbm").json()[0]["id"]
    fields = {f["key"]: f for f in op.get(f"/api/documents/{doc}").json()["fields"]}
    if "fuel_type" not in fields:
        op.post(f"/api/documents/{doc}/fields", json={"key": "fuel_type", "value": "Solar"})
    r = op.patch(f"/api/documents/{doc}/fields/{fields['volume_l']['id']}", json={"value": "5.250"})
    assert {f["key"]: f["value_text"] for f in r.json()["fields"]}["volume_l"] == "5250"
    assert op.post(f"/api/documents/{doc}/validate").json()["status"] == "validated"  # label UI: Diajukan
    log = next(a for a in _audit(superadmin, company_id=op.company_id, entity="field") if a["action"] == "update")
    assert (log["before"]["value"], log["after"]["value"], log["user_id"]) == ("5000", "5250", op.user["id"])
    assert any(a["action"] == "submit" for a in _audit(superadmin, company_id=op.company_id, entity="document"))


# ------------------------------------------------------------------ TC-04 / FR-04
def test_tc04_approve_return_and_unassigned_company(make_company, make_reviewer):
    op, other = make_company(), make_company()
    adm = make_reviewer(op)
    ids = []
    for vol in (5000, 6000):
        d = op.upload((f"solar-{vol}.csv", f"No,Volume_L,Jenis BBM\n1,{vol},Solar\n".encode(), "text/csv"), type_code="bbm").json()[0]["id"]
        if "fuel_type" not in {f["key"] for f in op.get(f"/api/documents/{d}").json()["fields"]}:
            op.post(f"/api/documents/{d}/fields", json={"key": "fuel_type", "value": "Solar"})
        assert op.post(f"/api/documents/{d}/validate").status_code == 200
        ids.append(d)
    assert adm.post(f"/api/documents/{ids[0]}/approve").json()["status"] == "approved"
    assert adm.post(f"/api/documents/{ids[1]}/reject", json={"reason": "Volume tidak sesuai faktur"}).json()["status"] == "rejected"
    note = op.get(f"/api/documents/{ids[1]}").json()
    assert "Volume tidak sesuai faktur" in str(note)  # perusahaan melihat catatannya
    r = adm.get(f"/api/periods/{other.period_id}/documents", headers={"X-Company-Id": str(other.company_id)})
    assert r.status_code in (403, 404)


# ------------------------------------------------------------------ TC-05 / FR-05
def test_tc05_requirement_status_needs_reason(make_company, superadmin):
    op = make_company()
    url = f"/api/superadmin/companies/{op.company_id}/requirements"
    for reason in (None, "", "terlalu pendek", " " * 20):
        r = superadmin.put(f"{url}/bbm", json={"status": "not_applicable", "reason": reason})
        assert r.status_code == 422, reason
    assert superadmin.put(f"{url}/produksi", json={"status": "not_applicable", "reason": REASON}).status_code == 422
    assert superadmin.put(f"{url}/bbm", json={"status": "not_applicable", "reason": REASON}).status_code == 200
    now = {x["code"]: x["status"] for x in op.get("/api/company/requirements").json()["requirements"]}
    assert (now["bbm"], now["produksi"]) == ("not_applicable", "required")


def test_tc05_profile_dry_run_then_apply(make_company, superadmin):
    op = make_company()
    name = f"Profil {uuid.uuid4().hex[:6]}"
    assert superadmin.post("/api/superadmin/profiles", json={"name": name + " x", "items": {"produksi": "not_applicable"}}).status_code == 422
    pid = superadmin.post("/api/superadmin/profiles", json={"name": name, "items": {"b3": "not_applicable", "air": "not_applicable"}}).json()["id"]

    def status(code):
        return {x["code"]: x["status"] for x in op.get("/api/company/requirements").json()["requirements"]}[code]

    before = status("b3")
    dry = superadmin.post(f"/api/superadmin/profiles/{pid}/apply", json={"company_ids": [op.company_id]}).json()
    assert dry["dry_run"] is True and dry["needs_reason"] is True
    assert {c["code"] for c in dry["companies"][0]["changes"]} == {"b3", "air"}
    assert status("b3") == before  # dry run tidak menyimpan
    body = {"company_ids": [op.company_id], "dry_run": False}
    assert superadmin.post(f"/api/superadmin/profiles/{pid}/apply", json=body).status_code == 422  # b3 = Scope 1/2
    assert superadmin.post(f"/api/superadmin/profiles/{pid}/apply", json={**body, "reason": REASON}).status_code == 200
    assert status("b3") == status("air") == "not_applicable"


def test_tc05_exception_requests_are_decided(make_company, superadmin):
    op = make_company()
    assert op.post("/api/company/exception-requests", json={"type_code": "produksi", "requested_status": "not_applicable", "reason": REASON}).status_code == 422
    ids = {}
    for code in ("transport", "air"):
        r = op.post("/api/company/exception-requests", json={"type_code": code, "requested_status": "not_applicable", "reason": REASON})
        assert r.status_code == 201, r.text
        ids[code] = r.json()["id"]
    assert op.post("/api/company/exception-requests", json={"type_code": "air", "requested_status": "not_applicable", "reason": REASON}).status_code == 409
    url = "/api/superadmin/exceptions/{}/decide"
    assert superadmin.post(url.format(ids["transport"]), json={"decision": "approved"}).json()["status"] == "approved"
    assert superadmin.post(url.format(ids["air"]), json={"decision": "rejected"}).status_code == 422  # wajib alasan
    assert superadmin.post(url.format(ids["air"]), json={"decision": "rejected", "note": "Bukti belum cukup"}).json()["status"] == "rejected"
    assert superadmin.post(url.format(ids["air"]), json={"decision": "approved"}).status_code == 409
    now = {x["code"]: x["status"] for x in op.get("/api/company/requirements").json()["requirements"]}
    assert (now["transport"], now["air"]) == ("not_applicable", "optional")


# ------------------------------------------------------------------ TC-06 / FR-06
def test_tc06_update_approve_and_unused_factor_does_not_block(make_company, make_reviewer):
    op = make_company()  # baja: kategori kebun (pupuk, lahan, pome) otomatis Tidak berlaku
    adm = make_reviewer(op)
    factors = {f["code"]: f for f in adm.get("/api/factors").json()}
    assert op.put(f"/api/factors/{factors['peat_co2']['id']}", json={"value": "1", "source": "Uji"}).status_code == 403
    diesel = next(f for c, f in factors.items() if "diesel" in c)
    r = adm.put(f"/api/factors/{diesel['id']}", json={"value": "2.70", "source": "KLHK 2025"}).json()
    assert (float(r["value"]), r["source"], r["status"], r["version"]) == (2.7, "KLHK 2025", "draft", diesel["version"] + 1)
    assert adm.gates(op.period_id)["factors"] is False
    for code, f in factors.items():
        if code != "peat_co2":
            assert adm.post(f"/api/factors/{f['id']}/approve").json()["status"] == "approved"
    assert adm.gates(op.period_id)["factors"] is True  # peat_co2 (lahan) masih draf, tetapi tidak dipakai


# ------------------------------------------------------------------ TC-07 / FR-07
def test_tc07_lock_needs_every_requirement(make_company, make_reviewer):
    op = make_company()
    adm = make_reviewer(op)
    r = adm.post(f"/api/periods/{op.period_id}/lock")
    assert r.status_code == 409 and any(not g["ok"] for g in r.json()["detail"]["gates"])
    assert op.post(f"/api/periods/{op.period_id}/lock").status_code == 403


def test_tc07_lock_keeps_requirement_snapshot_and_reopen_raises_version(steel_ready, superadmin):
    from app.database import SessionLocal
    from app.models import ReportingPeriod

    op, adm, _ = steel_ready
    assert adm.post(f"/api/periods/{op.period_id}/lock").status_code == 200
    r = superadmin.put(f"/api/superadmin/companies/{op.company_id}/requirements/transport", json={"status": "not_applicable", "reason": REASON})
    assert r.status_code == 200
    with SessionLocal() as db:
        p = db.get(ReportingPeriod, op.period_id)
        assert (p.status, p.version) == ("locked", 1)
        assert p.requirements_snapshot["transport"]["status"] == "optional"  # status saat dikunci
        assert p.requirements_snapshot["lahan"]["status"] == "not_applicable"
    assert adm.post(f"/api/periods/{op.period_id}/reopen").json() == {"status": "open", "version": 2}


# ------------------------------------------------------------------ TC-08 / FR-08
def test_tc08_locked_exports_list_excluded_categories(steel_ready):
    op, adm, _ = steel_ready
    assert adm.post(f"/api/periods/{op.period_id}/lock").status_code == 200
    wb = load_workbook(io.BytesIO(op.get(f"/api/periods/{op.period_id}/export.xlsx").content))
    cells = {str(c) for row in wb["Kategori dikecualikan"].iter_rows(values_only=True) for c in row if c}
    assert {"lahan", "pupuk", "pome"} <= cells
    assert any("FINAL" in str(c) for row in wb["Ringkasan"].iter_rows(values_only=True) for c in row)
    text = " ".join(str(c) for ws in wb for row in ws.iter_rows(values_only=True) for c in row if c)
    assert "01_Baja_Listrik_Tagihan_PLN.pdf" in text  # jejak data ke dokumen sumber
    root = ET.fromstring(op.get(f"/api/periods/{op.period_id}/export.xml").content)
    cats = root.findall("ExcludedCategories/Category")
    assert {c.get("code") for c in cats} == {"lahan", "pupuk", "pome"} and all(c.text for c in cats)


# ------------------------------------------------------------------ TC-09 / FR-09
def test_tc09_statement_draft_final_superseded(client, steel_ready):
    op, adm, _ = steel_ready
    url = f"/api/periods/{op.period_id}/statement"
    draft = op.get(url).json()
    assert (draft["status"], draft["code"], draft["sha256"]) == ("draft", None, None)
    assert adm.post(f"/api/periods/{op.period_id}/lock").status_code == 200
    final = op.get(url).json()
    assert final["status"] == "final" and len(final["sha256"]) == 64
    pub = client.get(f"/api/public/statements/{final['code']}").json()
    assert (pub["status"], pub["sha256"]) == ("valid", final["sha256"])
    adm.post(f"/api/periods/{op.period_id}/reopen")
    assert client.get(f"/api/public/statements/{final['code']}").json()["status"] == "superseded"
    assert client.get("/api/public/statements/0000-0000-0000-0000").status_code == 404


# ------------------------------------------------------------------ TC-10 / FR-10
def test_tc10_audit_covers_the_whole_flow(client, steel_ready, superadmin):
    op, adm, _ = steel_ready
    superadmin.put(f"/api/superadmin/companies/{op.company_id}/requirements/b3", json={"status": "not_applicable", "reason": REASON})
    factor = adm.get("/api/factors").json()[0]
    adm.put(f"/api/factors/{factor['id']}", json={"value": "9.9", "source": "Uji audit"})
    adm.post(f"/api/factors/{factor['id']}/approve")
    op.post(f"/api/periods/{op.period_id}/calculate", json={})
    assert adm.post(f"/api/periods/{op.period_id}/lock").status_code == 200
    adm.post(f"/api/periods/{op.period_id}/reopen")
    rows = _audit(superadmin, company_id=op.company_id)
    seen = {(a["entity"], a["action"]) for a in rows}
    assert {("company", "register"), ("admin", "assign"), ("document", "upload"), ("document", "submit"), ("document", "approve"),
            ("requirement", "set_status"), ("factor", "update"), ("factor", "approve"), ("calculation", "calculate"),
            ("period", "lock"), ("statement", "issue"), ("period", "reopen")} <= seen
    assert all(a["user_id"] for a in rows)
    f = next(a for a in rows if (a["entity"], a["action"]) == ("factor", "update"))
    assert (float(f["before"]["value"]), f["after"]["value"], f["user_id"]) == (float(factor["value"]), "9.9", adm.user["id"])
    assert client.get("/api/superadmin/audit").status_code == 401
    assert op.get("/api/superadmin/audit").status_code == 403
    assert adm.get("/api/superadmin/audit").status_code == 403


def test_tc10_cli_account_changes_are_audited(client, superadmin):
    from app import cli

    email = f"su-{uuid.uuid4().hex[:8]}@example.com"
    cli.main(["create-superadmin", "--email", email, "--name", "Super CLI", "--password", PASSWORD])
    uid = _login(client, email).json()["user"]["id"]
    cli.main(["set-password", "--email", email, "--password", "Sandi-Baru-456"])
    cli.main(["deactivate", "--email", email])
    cli.main(["activate", "--email", email])
    rows = [a for a in _audit(superadmin, entity="user") if a["entity_id"] == str(uid) and a["action"] != "login"]
    assert [a["action"] for a in reversed(rows)] == ["create", "password", "deactivate", "activate"]
    assert all("CLI" in a["summary"] and "Sandi" not in str(a["after"]) for a in rows)
