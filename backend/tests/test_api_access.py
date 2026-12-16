"""Hak akses lewat HTTP sungguhan: tanpa login, antarperan, dan antarperusahaan."""
from __future__ import annotations

import re

import pytest

from .conftest import PASSWORD, register_payload

PUBLIC = {("post", "/api/auth/register"), ("post", "/api/auth/login"), ("get", "/api/health"),
          ("get", "/api/public/statements/{code}")}


def test_every_private_endpoint_rejects_anonymous(client):
    """Membaca daftar endpoint dari OpenAPI, jadi endpoint baru otomatis ikut diuji."""
    leaks, seen = [], 0
    for path, methods in client.get("/openapi.json").json()["paths"].items():
        for m in methods:
            seen += 1
            if (m, path) in PUBLIC:
                continue
            url = re.sub(r"\{[^}]+\}", "1", path.replace("{channel}", "review"))
            r = client.request(m, url, json={} if m in ("post", "put", "patch") else None)
            if r.status_code != 401:
                leaks.append((m, path, r.status_code))
    assert seen > 80
    assert leaks == []


@pytest.mark.parametrize("token", ["", "abc", "eyJhbGciOiJub25lIn0.eyJzdWIiOiIxIn0."])
def test_bad_token_is_rejected(client, token):
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_company_cannot_touch_another_company(make_company):
    a, b = make_company(name="PT Satu"), make_company(name="PT Dua")
    doc = a.upload(("solar.csv", b"No,Volume_L\n1,5000\n", "text/csv"), type_code="bbm").json()[0]
    for method, url in [("GET", f"/api/documents/{doc['id']}"), ("GET", f"/api/documents/{doc['id']}/file"),
                        ("GET", f"/api/documents/{doc['id']}/pages/0"), ("POST", f"/api/documents/{doc['id']}/validate"),
                        ("DELETE", f"/api/documents/{doc['id']}"), ("GET", f"/api/periods/{a.period_id}/dashboard"),
                        ("GET", f"/api/periods/{a.period_id}/audit"), ("GET", f"/api/periods/{a.period_id}/export.xlsx")]:
        assert b.request(method, url).status_code == 404, (method, url)
    assert b.get(f"/api/messages/{a.company_id}/review").status_code == 403
    # header X-Company-Id dari akun perusahaan diabaikan
    assert b.get("/api/company", headers={"X-Company-Id": str(a.company_id)}).json()["name"] == "PT Dua"
    assert len(a.documents()) == 1


def test_reviewer_only_sees_assigned_company(make_company, make_reviewer, superadmin):
    a, b = make_company(), make_company()
    adm = make_reviewer(a)
    assert adm.get("/api/company").status_code == 200
    assert adm.get("/api/company", headers={"X-Company-Id": str(b.company_id)}).status_code == 403
    superadmin.delete(f"/api/superadmin/admins/{adm.user['id']}/companies/{a.company_id}")
    assert adm.get("/api/company").status_code == 403


def test_roles_are_separated(make_company, make_reviewer, superadmin):
    op = make_company()
    adm = make_reviewer(op)
    doc = op.upload(("solar.csv", b"No,Volume_L\n1,5000\n", "text/csv"), type_code="bbm").json()[0]["id"]
    assert op.post(f"/api/documents/{doc}/approve").status_code == 403
    assert op.post(f"/api/periods/{op.period_id}/lock").status_code == 403
    assert op.get("/api/superadmin/companies").status_code == 403
    assert adm.post(f"/api/documents/{doc}/validate").status_code == 403
    assert adm.delete(f"/api/documents/{doc}").status_code == 403
    assert adm.get("/api/superadmin/admins").status_code == 403
    assert superadmin.get(f"/api/documents/{doc}", headers={"X-Company-Id": str(op.company_id)}).status_code == 403


def test_deactivated_reviewer_loses_access_immediately(make_company, make_reviewer, superadmin):
    adm = make_reviewer(make_company())
    assert superadmin.patch(f"/api/superadmin/admins/{adm.user['id']}", json={"is_active": False}).status_code == 200
    assert adm.get("/api/company").status_code == 401


def test_login_errors_do_not_reveal_accounts(client):
    data = register_payload()
    client.post("/api/auth/register", json=data)
    wrong = client.post("/api/auth/login", json={"email": data["account"]["email"], "password": "salah-sekali"})
    unknown = client.post("/api/auth/login", json={"email": "tidak-ada@example.com", "password": "salah-sekali"})
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())
    assert wrong.status_code == 401
    assert client.post("/api/auth/login", json={"email": data["account"]["email"].upper(), "password": PASSWORD}).status_code == 200


@pytest.mark.xfail(strict=True, reason="Temuan: token lama tetap berlaku setelah kata sandi diganti")
def test_old_token_is_revoked_after_password_change(make_company):
    op = make_company()
    assert op.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": PASSWORD + "x"}).status_code == 204
    assert op.get("/api/auth/me").status_code == 401
