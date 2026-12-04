"""Katalog jenis dokumen, faktor emisi bawaan, dan pendaftaran perusahaan baru."""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.catalog import DEFAULT_FACTORS, DOC_TYPES, PRECURSOR_DEFAULT_FACTORS
from ..i18n import EXACT
from ..models import Company, DocumentType, EmissionFactor, Facility, Product, ReportingPeriod, User
from ..schemas import RegisterIn
from ..security import hash_password
from . import audit


def seed_document_types(db: Session) -> None:
    """Sinkronkan 10 jenis bawaan dari core/catalog.py.

    Metadata (nama, skema field, aturan pengaman) selalu mengikuti kode. `default_status` dan deskripsi hanya
    diisi bila masih kosong (database baru / hasil migrasi), karena setelah itu nilainya milik superadmin.
    """
    existing = {c for (c,) in db.execute(select(DocumentType.code))}
    for dt in DOC_TYPES:
        schema = [{"key": f.key, "label": f.label, "unit": f.unit, "kind": f.kind, "required": f.required, "default": f.default} for f in dt.fields]
        row = db.get(DocumentType, dt.code) if dt.code in existing else None
        if not row:
            row = DocumentType(code=dt.code)
            db.add(row)
        row.name, row.no, row.scope, row.field_schema = dt.name, dt.no, dt.scope, schema
        row.name_en = EXACT.get(dt.name)
        # deskripsi boleh diubah superadmin → hanya diisi dari katalog bila masih kosong
        if not row.description:
            row.description = dt.description
        if row.description_en is None:
            row.description_en = EXACT.get(dt.description)
        row.builtin, row.active = True, True
        row.can_exclude, row.has_default, row.scope12 = dt.can_exclude, dt.has_default, dt.scope12
        if not row.default_status:
            row.default_status = dt.default_status
        row.required = row.default_status == "required"
    db.commit()


def create_company_factors(db: Session, company: Company) -> None:
    have = {c for (c,) in db.execute(select(EmissionFactor.code).where(EmissionFactor.company_id == company.id))}
    for f in DEFAULT_FACTORS:
        if f.code in have:
            continue
        db.add(EmissionFactor(company_id=company.id, code=f.code, name=f.name, value=f.value, unit=f.unit,
                              source=f.source, status="approved" if f.approved else "draft"))


def ensure_all_company_factors(db: Session) -> int:
    """Faktor bawaan yang baru ditambahkan ke katalog (mis. MFO, LPG) dipasang juga di perusahaan lama,
    supaya jenis BBM tersebut tidak gagal dihitung atau diam-diam bernilai nol."""
    n = 0
    for company in db.scalars(select(Company)):
        have = {c for (c,) in db.execute(select(EmissionFactor.code).where(EmissionFactor.company_id == company.id))}
        missing = [f for f in DEFAULT_FACTORS if f.code not in have]
        if missing:
            create_company_factors(db, company)
            n += len(missing)
    # nama & satuan faktor nilai bawaan prekursor milik sistem mengikuti katalog (nilai & sumber tetap milik admin)
    spec = {f.code: f for f in PRECURSOR_DEFAULT_FACTORS}
    for row in db.scalars(select(EmissionFactor).where(EmissionFactor.code.in_(spec))):
        row.name, row.unit = spec[row.code].name, spec[row.code].unit
    db.commit()
    return n


# sumber lama bertanda placeholder → diganti dengan rujukan lengkap (hanya bila nilai belum diubah perusahaan)
_PLACEHOLDER = ("[VERIFIKASI", "[SUMBER]", "IPCC 2006 (turunan)")


def refresh_factor_sources(db: Session) -> int:
    """Perbarui teks sumber faktor bawaan yang masih placeholder. Nilai yang sudah diubah perusahaan tidak disentuh."""
    by_code = {f.code: f for f in DEFAULT_FACTORS}
    n = 0
    for row in db.scalars(select(EmissionFactor).where(EmissionFactor.code.in_(by_code))):
        spec = by_code[row.code]
        if not any(p in (row.source or "") for p in _PLACEHOLDER):
            continue
        if row.code == "gasoline_co2" and row.status == "draft" and row.value == Decimal("2.31"):
            row.value = spec.value  # dihitung ulang dari IPCC 2006: 2,30 kg CO2/L
        if row.value != spec.value:
            continue  # perusahaan memakai angkanya sendiri → sumbernya dibiarkan
        row.source = spec.source
        n += 1
    db.commit()
    return n


def register_company(db: Session, data: RegisterIn) -> tuple[User, Company]:
    company = Company(**data.company.model_dump())
    db.add(company)
    db.flush()
    for fac in data.facilities:
        db.add(Facility(company_id=company.id, **fac.model_dump()))
    seen = set()
    for p in data.products:
        if p.code in seen:
            continue
        seen.add(p.code)
        db.add(Product(company_id=company.id, **p.model_dump()))
    user = User(company_id=company.id, name=data.account.name, email=data.account.email.lower(),
                password_hash=hash_password(data.account.password), role="company")
    db.add(user)
    db.add(ReportingPeriod(company_id=company.id, year=data.first_year))
    create_company_factors(db, company)
    db.flush()
    audit.log(db, user, company.id, "company", company.id, "register", f"Perusahaan {company.name} terdaftar")
    return user, company
