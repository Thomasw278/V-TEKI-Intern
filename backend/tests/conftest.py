"""Lingkungan tes: database, folder unggahan, dan JWT secret sendiri. Tidak pernah memakai backend/.env.

Bawaan: SQLite sementara. Untuk MySQL/MariaDB isi TEST_DATABASE_URL; nama databasenya WAJIB berakhiran `_test`
karena seluruh tabelnya dihapus di awal sesi.
"""
from __future__ import annotations

import os
import secrets
import shutil
import tempfile
import uuid
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="karbonlens_test_"))
_URL = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{(_TMP / 'test.db').as_posix()}"
if not _URL.startswith("sqlite") and not _URL.split("?")[0].endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL harus menunjuk ke database berakhiran _test")
# harus diisi sebelum modul app diimpor: engine dibuat saat impor
os.environ.update(DATABASE_URL=_URL, JWT_SECRET=secrets.token_urlsafe(48), STORAGE_DIR=str(_TMP / "storage"),
                  APP_ENV="development", TESSERACT_CMD="")

import pytest
from fastapi.testclient import TestClient

PASSWORD = "Sandi-Uji-123"
BAJA = [{"code": "HRC", "name": "Hot rolled coil", "cn_code": "7208 51 20", "price_per_kg": "9500"},
        {"code": "WR", "name": "Wire rod", "cn_code": "7213 91 10", "price_per_kg": "9000"}]
DOCS_DIR = Path(__file__).resolve().parents[2] / "docs" / "dokumen-uji-cbam"


def pytest_configure(config):
    config.addinivalue_line("markers", "mysql: hanya bermakna di MySQL/MariaDB (butuh TEST_DATABASE_URL)")


def pytest_collection_modifyitems(items):
    if _URL.startswith("sqlite"):
        for it in items:
            if it.get_closest_marker("mysql"):
                it.add_marker(pytest.mark.skip(reason="butuh TEST_DATABASE_URL ke MySQL/MariaDB"))


class Account:
    """Akun yang sudah login. `client` dipakai bersama; header otorisasi ditambahkan per permintaan."""

    def __init__(self, client: TestClient, payload: dict, company_id: int | None = None):
        self.client, self.user = client, payload["user"]
        self.headers = {"Authorization": f"Bearer {payload['access_token']}"}
        self.company_id = company_id or self.user["company_id"]
        if company_id:
            self.headers["X-Company-Id"] = str(company_id)
        self.period_id = payload["periods"][0]["id"] if payload.get("periods") else None

    def request(self, method: str, url: str, **kw):
        return self.client.request(method, url, headers={**self.headers, **kw.pop("headers", {})}, **kw)

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)

    def put(self, url, **kw):
        return self.request("PUT", url, **kw)

    def patch(self, url, **kw):
        return self.request("PATCH", url, **kw)

    def delete(self, url, **kw):
        return self.request("DELETE", url, **kw)

    def upload(self, *files: tuple[str, bytes, str], **data):
        return self.post(f"/api/periods/{self.period_id}/documents", files=[("files", f) for f in files], data=data)

    def documents(self) -> list[dict]:
        return self.get(f"/api/periods/{self.period_id}/documents").json()

    def gates(self, period_id: int) -> dict[str, bool]:
        return {g["key"]: g["ok"] for g in self.get(f"/api/periods/{period_id}/gates").json()}


@pytest.fixture(scope="session")
def client():
    from app import models  # noqa: F401
    from app.database import Base, engine
    from app.main import app

    Base.metadata.drop_all(engine)
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    Base.metadata.drop_all(engine)
    engine.dispose()
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_login_limit():
    from app.routers import auth

    auth._FAILS.clear()
    yield
    auth._FAILS.clear()


def register_payload(name: str = "PT Uji", products: list[dict] | None = None, year: int = 2026, **company) -> dict:
    return {"company": {"name": name, "sector": "Besi & baja", "address": "Jl. Uji 1", "allocation_method": "mass", **company},
            "facilities": [{"name": "Pabrik 1", "type": "pabrik"}], "products": products or BAJA,
            "account": {"name": "Operator", "email": f"op-{uuid.uuid4().hex[:10]}@example.com", "password": PASSWORD},
            "first_year": year}


@pytest.fixture
def make_company(client):
    def make(**kw) -> Account:
        r = client.post("/api/auth/register", json=register_payload(**kw))
        assert r.status_code == 201, r.text
        return Account(client, r.json())
    return make


@pytest.fixture
def superadmin(client) -> Account:
    from app.database import SessionLocal
    from app.models import User
    from app.security import hash_password

    email = f"su-{uuid.uuid4().hex[:10]}@example.com"
    with SessionLocal() as db:
        db.add(User(company_id=None, name="Super", email=email, role="superadmin", password_hash=hash_password(PASSWORD)))
        db.commit()
    return Account(client, client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json())


@pytest.fixture
def make_reviewer(client, superadmin):
    """Admin peninjau yang dibuat & ditugaskan superadmin lewat API, sama seperti di halaman web."""
    def make(company: Account) -> Account:
        email = f"adm-{uuid.uuid4().hex[:10]}@example.com"
        r = superadmin.post("/api/superadmin/admins", json={"email": email, "name": "Peninjau", "password": PASSWORD})
        assert r.status_code == 201, r.text
        r = superadmin.post(f"/api/superadmin/admins/{r.json()['id']}/companies/{company.company_id}")
        assert r.status_code == 200, r.text
        payload = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()
        return Account(client, payload, company_id=company.company_id)
    return make


@pytest.fixture
def steel_ready(make_company, make_reviewer):
    """Perusahaan baja dengan 5 dokumen disetujui, faktor disetujui, dan kalkulasi terbaru: siap dikunci."""
    op = make_company()
    adm = make_reviewer(op)
    files = [(p.name, p.read_bytes(), "application/pdf") for p in sorted((DOCS_DIR / "baja").glob("*.pdf"))]
    assert op.upload(*files).status_code == 201
    for d in op.documents():
        assert op.post(f"/api/documents/{d['id']}/validate").status_code == 200, d
        assert adm.post(f"/api/documents/{d['id']}/approve").status_code == 200, d
    for f in adm.get("/api/factors").json():
        assert adm.post(f"/api/factors/{f['id']}/approve").status_code == 200
    r = op.post(f"/api/periods/{op.period_id}/calculate", json={})
    assert r.status_code == 200, r.text
    return op, adm, r.json()
