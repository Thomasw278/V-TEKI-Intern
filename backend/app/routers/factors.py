import re

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, company_ctx, ctx_roles
from ..models import EmissionFactor, ReportingPeriod, utcnow
from ..core.catalog import CBAM_SECTORS, country_iso, ets_country, precursor_default_code
from ..schemas import FactorOut, FactorUpdate, PrecursorDefaultIn
from ..services import audit
from ..services.period import mark_changed

router = APIRouter(prefix="/api/factors", tags=["faktor emisi"])


def _factor(fid: int, ctx: Ctx, db: Session) -> EmissionFactor:
    f = db.scalar(select(EmissionFactor).where(EmissionFactor.id == fid, EmissionFactor.company_id == ctx.company_id))
    if not f:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Faktor tidak ditemukan")
    return f


def _touch_open_periods(db: Session, company_id: int) -> None:
    for p in db.scalars(select(ReportingPeriod).where(ReportingPeriod.company_id == company_id,
                                                      ReportingPeriod.status != "locked")):
        mark_changed(p)


@router.get("", response_model=list[FactorOut])
def list_factors(ctx: Ctx = Depends(company_ctx), db: Session = Depends(get_db)):
    return db.scalars(select(EmissionFactor).where(EmissionFactor.company_id == ctx.company_id)
                      .order_by(EmissionFactor.id)).all()


@router.put("/{fid}", response_model=FactorOut)
def update_factor(fid: int, data: FactorUpdate, ctx: Ctx = Depends(ctx_roles("admin")),
                  db: Session = Depends(get_db)):
    """Admin mengubah nilai → versi baru berstatus draf (perlu disetujui ulang)."""
    f = _factor(fid, ctx, db)
    before = {"value": str(f.value), "source": f.source, "version": f.version}
    f.value, f.source, f.version, f.status, f.approved_by, f.approved_at = (
        data.value, data.source, f.version + 1, "draft", None, None)
    audit.log(db, ctx.user, ctx.company_id, "factor", f.id, "update", f"Faktor {f.name} → {data.value} (v{f.version})",
              before, {"value": str(data.value), "source": data.source})
    _touch_open_periods(db, ctx.company_id)
    db.commit()
    return f


@router.post("/{fid}/approve", response_model=FactorOut)
def approve_factor(fid: int, ctx: Ctx = Depends(ctx_roles("admin")), db: Session = Depends(get_db)):
    f = _factor(fid, ctx, db)
    f.status, f.approved_by, f.approved_at = "approved", ctx.user.id, utcnow()
    audit.log(db, ctx.user, ctx.company_id, "factor", f.id, "approve", f"Menyetujui faktor {f.name} v{f.version}")
    _touch_open_periods(db, ctx.company_id)
    db.commit()
    return f


# ---------------------------------------------------------------- nilai bawaan prekursor per negara asal
COUNTRY_CODE = re.compile(r"^prec_def_[a-z_]+_(?:dir|indir)_[A-Z]{2}$")


@router.post("/precursor-defaults", response_model=list[FactorOut], status_code=201)
def upsert_precursor_default(data: PrecursorDefaultIn, ctx: Ctx = Depends(ctx_roles("admin")), db: Session = Depends(get_db)):
    """Admin mencatat nilai bawaan Default Values Act untuk satu sektor & negara asal (Annex IV titik 4.1).

    Dipakai mesin hitung sebelum nilai bawaan sektor. Disimpan sebagai dua faktor (langsung & tidak langsung)
    berstatus draf yang perlu disetujui, sama seperti faktor lain."""
    iso = country_iso(data.country)
    if not iso:
        raise HTTPException(422, f"Negara '{data.country}' tidak dikenali; tulis kode ISO 2 huruf (mis. CN, IN)")
    if ets_country(iso):
        raise HTTPException(422, f"Prekursor dari {iso} (EU ETS) tidak dihitung, jadi tidak perlu nilai bawaan")
    sector_name = CBAM_SECTORS[data.sector].lower()
    out = []
    for kind, value in (("dir", data.value_dir), ("indir", data.value_indir)):
        code = precursor_default_code(data.sector, kind, iso)
        f = db.scalar(select(EmissionFactor).where(EmissionFactor.company_id == ctx.company_id, EmissionFactor.code == code))
        before = {"value": str(f.value), "source": f.source, "version": f.version} if f else None
        if not f:
            f = EmissionFactor(company_id=ctx.company_id, code=code, version=0, unit="t CO2e/t",
                               name=f"Nilai bawaan prekursor {sector_name} — {'langsung' if kind == 'dir' else 'tidak langsung'} · {iso}")
            db.add(f)
        f.value, f.source, f.version, f.status, f.approved_by, f.approved_at = (
            value, data.source, (f.version or 0) + 1, "draft", None, None)
        db.flush()
        audit.log(db, ctx.user, ctx.company_id, "factor", f.id, "update" if before else "create",
                  f"Nilai bawaan prekursor {sector_name} {iso} ({kind}) → {value}", before,
                  {"value": str(value), "source": data.source})
        out.append(f)
    _touch_open_periods(db, ctx.company_id)
    db.commit()
    return out


@router.delete("/{fid}", status_code=204)
def delete_country_default(fid: int, ctx: Ctx = Depends(ctx_roles("admin")), db: Session = Depends(get_db)):
    """Hanya nilai bawaan prekursor per negara yang boleh dihapus; faktor bawaan katalog tetap ada."""
    f = _factor(fid, ctx, db)
    if not COUNTRY_CODE.match(f.code):
        raise HTTPException(status.HTTP_409_CONFLICT, "Faktor bawaan katalog tidak bisa dihapus; ubah nilainya saja")
    audit.log(db, ctx.user, ctx.company_id, "factor", f.id, "delete", f"Faktor {f.name} dihapus",
              {"value": str(f.value), "source": f.source}, None)
    db.delete(f)
    _touch_open_periods(db, ctx.company_id)
    db.commit()
    return Response(status_code=204)
