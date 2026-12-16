"""Alat pengelola sistem untuk akun superadmin (dijalankan di server, bukan dari aplikasi web).

Superadmin HANYA bisa dibuat dari sini; tidak ada API atau halaman pendaftaran untuk peran tersebut.
Admin peninjau tidak dibuat di sini: superadmin membuat, menugaskan, mengganti sandi, dan menonaktifkannya
di halaman Admin peninjau (/superadmin/admin), sehingga setiap perubahannya tercatat di log audit.

Contoh:
    python -m app.cli init-db
    python -m app.cli create-superadmin --email pengelola@karbonlens.id --name "Dewi Pengelola"
    python -m app.cli list-superadmins
    python -m app.cli set-password --email pengelola@karbonlens.id
    python -m app.cli deactivate --email pengelola@karbonlens.id
"""
from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import select

from . import models  # noqa: F401  (registrasi tabel)
from .database import Base, SessionLocal, engine, ensure_columns, migrate_legacy
from .models import User
from .security import hash_password
from .services import audit
from .services.requirements import migrate_requirements
from .services.setup import seed_document_types

ADMIN_IN_WEB = "akun admin peninjau dikelola superadmin di halaman Admin peninjau (/superadmin/admin)"


def _fail(msg: str) -> None:
    print(f"Gagal: {msg}", file=sys.stderr)
    sys.exit(1)


def _ask_password(given: str | None) -> str:
    if given:
        pw = given
    else:
        pw = getpass.getpass("Kata sandi (min. 8 karakter): ")
        if getpass.getpass("Ulangi kata sandi: ") != pw:
            _fail("kata sandi tidak sama")
    if len(pw) < 8:
        _fail("kata sandi minimal 8 karakter")
    return pw


def _prepare_db() -> None:
    Base.metadata.create_all(bind=engine)
    ensure_columns()
    migrate_legacy()


def _account(db, email: str) -> User:
    """Akun superadmin atau perusahaan. Akun admin peninjau ditolak: dikelola dari halaman superadmin."""
    u = db.scalar(select(User).where(User.email == email.lower()))
    if not u:
        _fail(f"akun {email} tidak ditemukan")
    if u.role == "admin":
        _fail(ADMIN_IN_WEB)
    return u


def init_db(_args) -> None:
    _prepare_db()
    with SessionLocal() as db:
        seed_document_types(db)
        for msg in migrate_requirements(db):
            print(msg)
    print("Tabel dan katalog dokumen siap.")


def create_superadmin(args) -> None:
    _prepare_db()
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.email == args.email.lower())):
            _fail(f"email {args.email} sudah dipakai")
        u = User(company_id=None, name=args.name, email=args.email.lower(), role="superadmin",
                 password_hash=hash_password(_ask_password(args.password)))
        db.add(u)
        db.flush()
        audit.log(db, None, None, "user", u.id, "create", f"Membuat superadmin {u.name} <{u.email}> lewat CLI")
        db.commit()
        print(f"Superadmin dibuat: {u.name} <{u.email}> (id {u.id}). Masuk lewat halaman login yang sama,")
        print("lalu buat admin peninjau di menu Admin peninjau.")


def list_superadmins(_args) -> None:
    with SessionLocal() as db:
        rows = db.scalars(select(User).where(User.role == "superadmin").order_by(User.id)).all()
        if not rows:
            print("Belum ada superadmin. Buat dengan: python -m app.cli create-superadmin --email ... --name ...")
        for u in rows:
            state = "" if u.is_active else "  [nonaktif]"
            last = u.last_login_at.strftime("%Y-%m-%d %H:%M") if u.last_login_at else "-"
            print(f"{u.id:>4}  {u.name} <{u.email}>{state}  ·  login terakhir: {last}")


def set_password(args) -> None:
    with SessionLocal() as db:
        u = _account(db, args.email)
        u.password_hash = hash_password(_ask_password(args.password))
        audit.log(db, None, u.company_id, "user", u.id, "password", f"Kata sandi {u.email} diganti lewat CLI")
        db.commit()
        print(f"Kata sandi {u.email} diganti.")


def set_active(args, active: bool) -> None:
    with SessionLocal() as db:
        u = _account(db, args.email)
        if not active and u.role == "superadmin":
            others = db.scalar(select(User.id).where(User.role == "superadmin", User.is_active.is_(True), User.id != u.id))
            if not others:
                _fail("ini satu-satunya superadmin aktif; buat superadmin lain dulu agar sistem tetap bisa dikelola")
        u.is_active = active
        audit.log(db, None, u.company_id, "user", u.id, "activate" if active else "deactivate",
                  f"Akun {u.email} {'diaktifkan' if active else 'dinonaktifkan'} lewat CLI")
        db.commit()
        print(f"{u.email} {'diaktifkan' if active else 'dinonaktifkan'}.")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m app.cli", description="Pengelolaan superadmin KarbonLens.",
                                 epilog=f"Catatan: {ADMIN_IN_WEB}.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db", help="buat tabel & katalog dokumen").set_defaults(fn=init_db)
    p = sub.add_parser("create-superadmin", help="buat akun superadmin (pengelola sistem)")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--password", help="kosongkan untuk diketik tersembunyi")
    p.set_defaults(fn=create_superadmin)
    sub.add_parser("list-superadmins", help="daftar akun superadmin").set_defaults(fn=list_superadmins)
    p = sub.add_parser("set-password", help="atur ulang kata sandi akun superadmin atau perusahaan")
    p.add_argument("--email", required=True)
    p.add_argument("--password")
    p.set_defaults(fn=set_password)
    for name, active in (("activate", True), ("deactivate", False)):
        p = sub.add_parser(name, help=f"{'aktifkan' if active else 'nonaktifkan'} akun superadmin atau perusahaan")
        p.add_argument("--email", required=True)
        p.set_defaults(fn=lambda a, _v=active: set_active(a, _v))
    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
