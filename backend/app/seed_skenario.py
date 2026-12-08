"""Mengisi akun demo untuk 3 skenario alur kerja KarbonLens langsung ke database backend.

Yang dibuat:
  - 1 superadmin (hierarki tertinggi)
  - 3 skenario, masing-masing: 1 perusahaan + 1 akun perusahaan + 1 admin peninjau
    yang langsung ditugaskan oleh superadmin ke perusahaan tersebut.

Skrip ini aman dijalankan berulang: akun/perusahaan yang emailnya sudah ada dilewati, tidak ditimpa.
Semua penugasan dicatat di log audit atas nama superadmin, sama seperti lewat halaman web.

Jalankan dari folder backend (memakai DATABASE_URL di .env):
    python -m app.seed_skenario
    python -m app.seed_skenario --password "sandilain"      # ganti kata sandi (bawaan: ukdwseru)
    python -m app.seed_skenario --skenario 1                      # hanya skenario 1
"""
from __future__ import annotations

import argparse
import sys
from decimal import Decimal

from sqlalchemy import select

from .cli import _prepare_db
from .database import SessionLocal
from .models import AdminCompany, Company, User
from .schemas import RegisterIn
from .security import hash_password
from .services import audit
from .services.setup import register_company, seed_document_types

SUPERADMIN = {"name": "Dewi Pengelola", "email": "pengelola@vteki.id"}

SKENARIO = [
    {
        "judul": "Skenario 1 - Besi & baja",
        "admin": {"name": "Budi Peninjau", "email": "budi.peninjau@vteki.id"},
        "register": {
            "company": {"name": "PT Baja Uji Nusantara", "legal_id": "01.234.567.8-401.000", "sector": "Besi & baja",
                        "address": "Jl. Raya Anyer Km 12, Kawasan Industri", "province": "Banten", "city": "Cilegon",
                        "postal_code": "42435", "phone": "0254 310 001", "allocation_method": "mass", "grid_system": "jamali"},
            "facilities": [{"name": "Pabrik baja Cilegon", "type": "pabrik", "capacity_tph": Decimal("120")}],
            "products": [{"code": "HRC", "name": "Hot rolled coil", "cn_code": "7208 51 20", "price_per_kg": Decimal("9500")}],
            "account": {"name": "Rina Operator", "email": "rina@bajauji.id"},
        },
    },
    {
        "judul": "Skenario 2 - Semen",
        "admin": {"name": "Citra Peninjau", "email": "citra.peninjau@vteki.id"},
        "register": {
            "company": {"name": "PT Semen Uji Perkasa", "legal_id": "02.345.678.9-402.000", "sector": "Semen",
                        "address": "Jl. Raya Tuban Km 5", "province": "Jawa Timur", "city": "Tuban",
                        "postal_code": "62356", "phone": "0356 711 002", "allocation_method": "mass", "grid_system": "jamali"},
            "facilities": [{"name": "Pabrik semen Tuban", "type": "pabrik", "capacity_tph": Decimal("400")}],
            "products": [{"code": "KLINKER", "name": "Klinker", "cn_code": "2523 10 00", "price_per_kg": Decimal("900")}],
            "account": {"name": "Sari Operator", "email": "sari@semenuji.id"},
        },
    },
    {
        "judul": "Skenario 3 - Pupuk",
        "admin": {"name": "Eko Peninjau", "email": "eko.peninjau@vteki.id"},
        "register": {
            "company": {"name": "PT Pupuk Uji Nitrogen", "legal_id": "03.456.789.0-403.000", "sector": "Pupuk",
                        "address": "Jl. Jenderal Ahmad Yani, Kawasan Industri Gresik", "province": "Jawa Timur", "city": "Gresik",
                        "postal_code": "61119", "phone": "031 398 1003", "allocation_method": "mass", "grid_system": "jamali"},
            "facilities": [{"name": "Pabrik pupuk Gresik", "type": "pabrik", "capacity_tph": Decimal("80")}],
            "products": [{"code": "AN", "name": "Amonium nitrat", "cn_code": "3102 30 10", "price_per_kg": Decimal("7000")}],
            "account": {"name": "Dimas Operator", "email": "dimas@pupukuji.id"},
        },
    },
]


def _user(db, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def ensure_superadmin(db, pw: str) -> User:
    u = _user(db, SUPERADMIN["email"])
    if u:
        if u.role != "superadmin":
            sys.exit(f"Gagal: {u.email} sudah dipakai akun berperan {u.role}")
        print(f"  = superadmin sudah ada: {u.email}")
        return u
    u = User(company_id=None, name=SUPERADMIN["name"], email=SUPERADMIN["email"], role="superadmin", password_hash=hash_password(pw))
    db.add(u)
    db.flush()
    print(f"  + superadmin dibuat: {u.email}")
    return u


def ensure_admin(db, su: User, data: dict, pw: str) -> User:
    u = _user(db, data["email"])
    if u:
        if u.role != "admin":
            sys.exit(f"Gagal: {u.email} sudah dipakai akun berperan {u.role}")
        print(f"  = admin peninjau sudah ada: {u.email}")
        return u
    u = User(company_id=None, name=data["name"], email=data["email"], role="admin", password_hash=hash_password(pw))
    db.add(u)
    db.flush()
    audit.log(db, su, None, "admin", u.id, "create", f"Membuat admin peninjau {u.name}")
    print(f"  + admin peninjau dibuat: {u.email}")
    return u


def ensure_company(db, reg: dict, pw: str, year: int) -> Company:
    u = _user(db, reg["account"]["email"])
    if u:
        if not u.company_id:
            sys.exit(f"Gagal: {u.email} sudah dipakai akun berperan {u.role}")
        c = db.get(Company, u.company_id)
        print(f"  = perusahaan sudah ada: {c.name} ({u.email})")
        return c
    data = RegisterIn(**{**reg, "account": {**reg["account"], "password": pw}, "first_year": year})
    user, c = register_company(db, data)  # sama persis dengan pendaftaran di /register
    db.flush()
    print(f"  + perusahaan didaftarkan: {c.name}, akun {user.email}")
    return c


def assign(db, su: User, admin: User, c: Company) -> None:
    if db.get(AdminCompany, (admin.id, c.id)):
        print(f"  = {admin.name} sudah ditugaskan ke {c.name}")
        return
    db.add(AdminCompany(admin_id=admin.id, company_id=c.id))
    audit.log(db, su, c.id, "admin", admin.id, "assign", f"Menugaskan {admin.name} meninjau {c.name}")
    print(f"  + {admin.name} ditugaskan ke {c.name}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m app.seed_skenario", description="Buat akun demo 3 skenario KarbonLens.")
    ap.add_argument("--password", default="ukdwseru", help="kata sandi untuk semua akun baru (min. 8 karakter)")
    ap.add_argument("--tahun", type=int, default=2025, help="tahun periode pelaporan pertama (bawaan 2025)")
    ap.add_argument("--skenario", type=int, choices=[1, 2, 3], action="append", help="pilih skenario; bisa diulang. Bawaan: semua")
    a = ap.parse_args(argv)
    if len(a.password) < 8:
        sys.exit("Gagal: kata sandi minimal 8 karakter")

    _prepare_db()
    with SessionLocal() as db:
        seed_document_types(db)
        su = ensure_superadmin(db, a.password)
        for i, sk in enumerate(SKENARIO, 1):
            if a.skenario and i not in a.skenario:
                continue
            print(f"\n{sk['judul']}")
            admin = ensure_admin(db, su, sk["admin"], a.password)
            company = ensure_company(db, sk["register"], a.password, a.tahun)
            assign(db, su, admin, company)
        db.commit()

    print("\nSelesai. Akun yang bisa dipakai login (kata sandi akun baru: sesuai --password):")
    print(f"  Superadmin      : {SUPERADMIN['email']}")
    for i, sk in enumerate(SKENARIO, 1):
        if a.skenario and i not in a.skenario:
            continue
        print(f"  Skenario {i}      : perusahaan {sk['register']['account']['email']}  |  admin peninjau {sk['admin']['email']}")


if __name__ == "__main__":
    main()
