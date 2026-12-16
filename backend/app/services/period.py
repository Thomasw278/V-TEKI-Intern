"""Menghubungkan database dengan logika inti: data aktivitas, validasi, kalkulasi, gerbang kunci."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..core.aggregation import DocInput, ProductSpec, build_activity
from ..core.engine import ActivityData, calculate, carbon_price_summary, needed_default_factors, verification_summary
from ..core.validation import Issue, ReqSpec, requirements, validate_cbam, validate_period
from ..models import (
    AuditLog, Calculation, Company, Document, EmissionFactor, Facility, Product, ReportingPeriod, User, utcnow,
)
from . import audit
from . import requirements as req


def doc_inputs(db: Session, period: ReportingPeriod) -> list[DocInput]:
    docs = db.scalars(
        select(Document).where(Document.period_id == period.id, Document.company_id == period.company_id)
        .options(selectinload(Document.fields))
    ).all()
    out = []
    for d in docs:
        n = max((f.item or 0 for f in d.fields), default=-1) + 1
        items: list[dict] = [{} for _ in range(n)]
        conf, confirmed = {}, {}
        for f in d.fields:
            i = f.item or 0
            items[i][f.key] = f.value_num if f.value_num is not None else f.value_text
            conf[(i, f.key)] = float(f.confidence or 0)
            confirmed[(i, f.key)] = bool(f.confirmed)
        out.append(DocInput(d.id, d.type_code, d.status, {}, conf, confirmed, d.doc_number, d.supplier, d.sha256,
                            items=items, name=d.original_name))
    return out


def factor_map(db: Session, company_id: int) -> tuple[dict[str, Decimal], dict[str, bool], list[EmissionFactor]]:
    rows = db.scalars(select(EmissionFactor).where(EmissionFactor.company_id == company_id)
                      .order_by(EmissionFactor.id)).all()
    return {r.code: Decimal(r.value) for r in rows}, {r.code: r.status == "approved" for r in rows}, list(rows)


def product_specs(db: Session, company_id: int) -> list[ProductSpec]:
    rows = db.scalars(select(Product).where(Product.company_id == company_id).order_by(Product.id)).all()
    return [ProductSpec(p.code, p.name, Decimal(p.price_per_kg or 1), p.cn_code or "") for p in rows]


def activity_table(db: Session, period: ReportingPeriod) -> dict:
    """Data aktivitas terstruktur: angka per kategori beserta dokumen & baris sumbernya."""
    docs, act, _, _ = analyse(db, period)
    groups: dict[tuple[str, str, str], dict] = {}
    for t in act.trace:
        k = (t["category"], t["metric"], t["unit"])
        g = groups.setdefault(k, {"category": t["category"], "metric": t["metric"], "unit": t["unit"], "value": 0.0,
                                  "sources": []})
        g["value"] += t["value"]
        g["sources"].append({"doc_id": t["doc_id"], "doc_name": t["doc_name"], "item": t["item"], "value": t["value"],
                             "note": t["note"]})
    return {"rows": list(groups.values()), "defaults_used": act.defaults_used, "excluded": act.excluded,
            "summary": {"ffb_processed_t": float(act.ffb_processed_t), "electricity_mwh": float(act.electricity_purchased_mwh),
                        "fuel_l": float(sum((f.volume_l for f in act.fuels), Decimal(0))), "n_applied_t": float(act.n_applied_t),
                        "pome_m3": float(act.pome_volume_m3), "peat_ha": float(act.peat_area_ha),
                        "transport_tkm": float(act.transport_tkm),
                        "products": [{"code": p.code, "tonnes": float(p.tonnes)} for p in act.products]}}


def cbam_info(period: ReportingPeriod) -> dict:
    """Data CBAM periode yang tersimpan: verifikasi (Pasal 8) dan harga karbon dibayar (Pasal 9)."""
    return {"verification": period.cbam_verification or {"status": "unverified"},
            "carbon_price": period.cbam_carbon_price or {"status": "unset", "entries": []},
            "certificate": period.cbam_certificate or {"price_eur": None, "obligation_share": None},
            "year": period.year}


def registration(db: Session, company_id: int) -> dict:
    """Kelengkapan data registrasi operator di registri CBAM (Reg. 2023/956 Pasal 10(2))."""
    c = db.get(Company, company_id)
    mills = db.scalars(select(Facility).where(Facility.company_id == company_id, Facility.type == "pabrik")).all()
    return {
        "legal_id": bool(c and c.legal_id), "address": bool(c and c.address), "main_activity": bool(c and c.main_activity),
        "parent_company": bool(c and c.parent_company),
        "coordinates": bool(mills) and all(f.latitude is not None and f.longitude is not None for f in mills),
        "installations": len(mills),
    }


GRID_NAMES = {"jamali": "Jawa-Madura-Bali", "sumatera": "Sumatera", "kalimantan": "Kalimantan", "sulawesi": "Sulawesi",
              "lainnya": "lainnya"}


def grid_factor_is_default(db: Session, company_id: int) -> bool:
    """Faktor listrik masih nilai awal katalog (belum diganti nilai resmi). Faktor ini menyumbang sebagian besar
    emisi batas CBAM, jadi nilai awal membuat hasil hanya perkiraan."""
    from ..core.catalog import FACTOR_BY_CODE  # noqa: PLC0415
    row = db.scalar(select(EmissionFactor).where(EmissionFactor.company_id == company_id, EmissionFactor.code == "grid_ef"))
    spec = FACTOR_BY_CODE["grid_ef"]
    return bool(row and Decimal(row.value) == spec.value and (row.source or "") == spec.source)


def grid_issue(db: Session, company_id: int, excluded) -> list[Issue]:
    if "listrik" in excluded or not grid_factor_is_default(db, company_id):
        return []
    c = db.get(Company, company_id)
    system = GRID_NAMES.get(c.grid_system if c else "", "")
    return [Issue("warning", "GRID_FACTOR_DEFAULT", "Faktor listrik masih nilai awal",
                  f"grid_ef 0,87 t CO2/MWh adalah nilai awal, bukan nilai resmi. Untuk jejak karbon pakai faktor sistem "
                  f"{system} dari Ditjen Ketenagalistrikan KESDM; untuk CBAM pakai nilai bawaan Indonesia dari Default "
                  "Values Act. Faktor ini menyumbang sebagian besar emisi batas CBAM.", "factor")]


def prepared_activity(db: Session, period: ReportingPeriod, specs: list[ReqSpec]) -> tuple[list[DocInput], ActivityData,
                                                                                         dict, dict]:
    excluded = req.excluded_map(specs)
    docs = doc_inputs(db, period)
    factors, approved, _ = factor_map(db, period.company_id)
    act = build_activity(docs, product_specs(db, period.company_id), factors, excluded)
    act.cbam_info = cbam_info(period)
    return docs, act, factors, approved


def analyse(db: Session, period: ReportingPeriod, specs: list[ReqSpec] | None = None,
            ) -> tuple[list[DocInput], ActivityData, list[Issue], list[dict]]:
    """`specs` = status kebutuhan yang dipakai; kosong → status efektif periode (snapshot bila terkunci)."""
    specs = specs if specs is not None else req.specs_for_period(db, period)
    excluded = req.excluded_map(specs)
    docs, act, factors, approved = prepared_activity(db, period, specs)
    pending = req.pending_exception_codes(db, period.company_id) if period.status != "locked" else []
    used = req.used_factors(approved, excluded, needed_default_factors(act, factors))
    issues = validate_period(docs, act, period.year, used, specs, pending)
    issues += validate_cbam(act, factors, registration(db, period.company_id))
    issues += grid_issue(db, period.company_id, excluded)
    reqs = requirements(docs, act.defaults_used, period.year, specs, palm=req.company_detection(db, period.company_id)["is_palm"])
    for r in reqs:
        r["exception_pending"] = r["code"] in pending
    return docs, act, issues, reqs


def run_calculation(db: Session, period: ReportingPeriod, user: User, gwp: str | None, alloc: str | None) -> Calculation:
    company = db.get(Company, period.company_id)
    gwp = gwp or company.gwp_set
    alloc = alloc or company.allocation_method
    specs = req.specs_for_period(db, period)
    excluded = req.excluded_map(specs)
    _, act, factors, approved = prepared_activity(db, period, specs)
    rows = factor_map(db, period.company_id)[2]
    needed = needed_default_factors(act, factors)
    result = calculate(act, factors, gwp, alloc)  # CalculationError ditangani router
    version = (db.scalar(select(func.max(Calculation.version)).where(Calculation.period_id == period.id)) or 0) + 1
    data = result.to_dict()
    data["defaults_used"] = act.defaults_used
    # kategori "Tidak berlaku" beserta alasan & penetapnya (dicantumkan di laporan)
    data["excluded"] = req.excluded_details(specs)
    # faktor sesuai kebutuhan (nilai bawaan prekursor) yang dipakai — dicantumkan di pernyataan
    data["needed_factors"] = sorted(needed)
    calc = Calculation(
        company_id=period.company_id, period_id=period.id, version=version, gwp_set=gwp, allocation_method=alloc,
        direct_t=result.direct_t, indirect_t=result.indirect_t, upstream_t=result.upstream_t, total_t=result.total_t,
        has_draft_factors=not all(req.used_factors(approved, excluded, needed).values()),
        factors_snapshot={r.code: {"value": str(r.value), "unit": r.unit, "status": r.status, "version": r.version,
                                   "source": r.source} for r in rows},
        result=data, created_by=user.id,
    )
    db.add(calc)
    if period.status == "open":
        period.status = "calculated"
    audit.log(db, user, period.company_id, "calculation", period.id, "calculate",
              f"Kalkulasi v{version} ({gwp}, alokasi {'ekonomi' if alloc == 'economic' else 'massa'}) total "
              f"{f'{result.total_t:,.0f}'.replace(',', '.')} t CO2e")
    db.commit()
    db.refresh(calc)
    return calc


def latest_calculation(db: Session, period: ReportingPeriod) -> Calculation | None:
    return db.scalar(select(Calculation).where(Calculation.period_id == period.id)
                     .order_by(Calculation.version.desc()).limit(1))


def gates(db: Session, period: ReportingPeriod, user: User, specs: list[ReqSpec] | None = None) -> list[dict]:
    """Syarat sebelum periode dikunci oleh admin peninjau. `specs` dipakai pratinjau perubahan status."""
    docs, act, issues, reqs = analyse(db, period, specs)
    factors, approved, _ = factor_map(db, period.company_id)
    calc = latest_calculation(db, period)
    required_ok = [r for r in reqs if r["required"]]
    complete = [r for r in required_ok if r["state"] in ("complete", "partial")]
    critical = [i for i in issues if i.severity == "critical"]
    drafts = [c for c, ok in req.used_factors(approved, act.excluded, needed_default_factors(act, factors)).items() if not ok]
    waiting = sum(1 for d in docs if d.status == "validated")
    # pembacaan di latar menulis field & data_changed_at; bila periode dikunci duluan, isinya berubah setelah terkunci
    reading = sum(1 for d in docs if d.status in ("uploaded", "processing"))
    fresh = bool(calc and period.data_changed_at and calc.created_at and calc.created_at >= period.data_changed_at)
    return [
        {"key": "role", "name": "Dikunci oleh admin peninjau", "ok": user.role == "admin",
         "note": "Hanya admin yang ditugaskan untuk perusahaan ini yang dapat mengunci periode."},
        {"key": "documents", "name": "Dokumen wajib tervalidasi", "ok": len(complete) == len(required_ok),
         "note": f"{len(complete)} dari {len(required_ok)} kategori wajib tervalidasi."},
        {"key": "reviewed", "name": "Semua pengajuan sudah ditinjau", "ok": waiting == 0 and reading == 0,
         "note": f"{waiting} dokumen menunggu persetujuan admin." if waiting else
         f"{reading} dokumen masih dibaca. Tunggu sampai selesai." if reading else "Tidak ada dokumen yang menunggu."},
        {"key": "critical", "name": "Tidak ada isu kritis", "ok": not critical,
         "note": f"{len(critical)} isu kritis terbuka." if critical else "0 isu kritis."},
        {"key": "factors", "name": "Faktor emisi disetujui", "ok": not drafts,
         "note": f"{len(drafts)} faktor masih draf." if drafts else "Semua faktor disetujui."},
        {"key": "fresh", "name": "Kalkulasi terbaru", "ok": fresh,
         "note": "Kalkulasi dijalankan setelah perubahan data terakhir." if fresh else
         "Jalankan kalkulasi ulang setelah perubahan data terakhir."},
    ]


def calc_is_stale(period: ReportingPeriod, calc: Calculation | None) -> bool:
    """Data (dokumen, faktor, status kebutuhan) berubah setelah kalkulasi terakhir → angkanya kedaluwarsa."""
    if not calc or period.status == "locked" or not period.data_changed_at or not calc.created_at:
        return False
    return calc.created_at < period.data_changed_at


def calc_freshness(period: ReportingPeriod, calc: Calculation | None) -> dict:
    stale = calc_is_stale(period, calc)
    return {"stale": stale, "stale_since": period.data_changed_at.isoformat() if stale else None}


def mark_changed(period: ReportingPeriod) -> None:
    period.data_changed_at = utcnow()
    if period.status == "calculated":
        period.status = "open"


def dashboard(db: Session, period: ReportingPeriod) -> dict:
    docs, act, issues, reqs = analyse(db, period)
    calc = latest_calculation(db, period)
    status_count: dict[str, int] = {}
    for d in docs:
        status_count[d.status] = status_count.get(d.status, 0) + 1
    # catatan "masuk" (login) bukan aktivitas pekerjaan → tidak ditampilkan di ringkasan
    recent = db.execute(
        select(AuditLog, User.name).join(User, User.id == AuditLog.user_id, isouter=True)
        .where(AuditLog.company_id == period.company_id, AuditLog.action != "login")
        .order_by(AuditLog.id.desc()).limit(8)
    ).all()
    company = db.get(Company, period.company_id)
    has_facility = db.scalar(select(func.count(Facility.id)).where(Facility.company_id == period.company_id)) or 0
    return {
        "period": {"id": period.id, "year": period.year, "status": period.status},
        "requirements": reqs,
        "complete_categories": sum(1 for r in reqs if r["state"] in ("complete", "partial")),
        "document_status": status_count,
        "documents_total": len(docs),
        "issues": [i.to_dict() for i in issues],
        "calculation": None if not calc else {
            "id": calc.id, "version": calc.version, "created_at": calc.created_at.isoformat() if calc.created_at else None,
            "total_t": float(calc.total_t), "direct_t": float(calc.direct_t), "indirect_t": float(calc.indirect_t),
            "upstream_t": float(calc.upstream_t), "has_draft_factors": calc.has_draft_factors,
            "lines": calc.result.get("lines", []), "allocations": calc.result.get("allocations", []),
            "excluded": calc.result.get("excluded", []), "cbam": calc.result.get("cbam"), **calc_freshness(period, calc),
        },
        # langkah awal untuk perusahaan baru (panduan di ringkasan)
        "setup": {
            "profile": bool(company and company.address and company.legal_id and has_facility),
            "documents": len(docs) > 0,
            "submitted": any(d.status in ("validated", "approved") for d in docs),
            "calculated": calc is not None,
        },
        "activity": [
            {"user": name or "Sistem", "summary": a.summary, "at": a.created_at.isoformat() if a.created_at else None}
            for a, name in recent
        ],
        "insights": insights(db, period, act),
    }


def _calc_point(c: Calculation) -> dict:
    cbam = (c.result or {}).get("cbam") or {}
    return {
        "version": c.version, "created_at": c.created_at.isoformat() if c.created_at else None,
        "total_t": float(c.total_t), "direct_t": float(c.direct_t), "indirect_t": float(c.indirect_t),
        "upstream_t": float(c.upstream_t), "cbam_t": cbam.get("embedded_total_t"),
        "see": {a["code"]: a.get("see_total") for a in (c.result or {}).get("allocations", [])},
    }


def insights(db: Session, period: ReportingPeriod, act: ActivityData) -> dict:
    """Bahan grafik ringkasan: tren antar tahun (kalkulasi terakhir tiap periode), riwayat versi periode ini,
    dan intensitas per ton TBS. Hanya membaca hasil kalkulasi yang sudah tersimpan."""
    periods = db.scalars(select(ReportingPeriod).where(ReportingPeriod.company_id == period.company_id)
                         .order_by(ReportingPeriod.year)).all()
    years = []
    for p in periods:
        c = latest_calculation(db, p)
        if c:
            years.append({"year": p.year, "period_id": p.id, "status": p.status, **_calc_point(c)})
    versions = db.scalars(select(Calculation).where(Calculation.period_id == period.id)
                          .order_by(Calculation.version)).all()
    return {
        "years": years,
        "versions": [_calc_point(c) for c in versions],
        "ffb_processed_t": float(act.ffb_processed_t),
        "electricity_mwh": float(act.electricity_purchased_mwh),
    }


# ---------------------------------------------------------------------------------------------
# Data CBAM periode & kesiapan (Reg. (EU) 2023/956)
# ---------------------------------------------------------------------------------------------
def cbam_readiness(db: Session, period: ReportingPeriod) -> list[dict]:
    """Daftar periksa sebelum angka batas CBAM dibagikan ke deklaran (importir)."""
    _, act, factors, _ = prepared_activity(db, period, req.specs_for_period(db, period))
    reg = registration(db, period.company_id)
    info = act.cbam_info
    from ..core.engine import precursor_plan  # noqa: PLC0415 — hanya dipakai di sini
    plan, _ = precursor_plan(act.materials, factors) if "material" not in act.excluded else ([], set())
    cp = carbon_price_summary(info.get("carbon_price"), 0)
    ver = verification_summary(info.get("verification"))
    calc = latest_calculation(db, period)
    stale = calc_is_stale(period, calc)
    return [
        {"key": "registration", "ok": reg["legal_id"] and reg["address"] and reg["main_activity"],
         "name": "Identitas operator", "ref": "Pasal 10(2)(a),(c)",
         "note": "NIB, alamat, dan kegiatan ekonomi utama terisi." if reg["legal_id"] and reg["address"] and reg["main_activity"]
         else "Lengkapi NIB, alamat, dan kegiatan ekonomi utama di Pengaturan → Profil."},
        {"key": "coordinates", "ok": reg["coordinates"], "name": "Koordinat instalasi", "ref": "Pasal 10(2)(b)",
         "note": f"{reg['installations']} pabrik dengan koordinat 6 desimal." if reg["coordinates"]
         else "Isi lintang & bujur (6 desimal) untuk setiap fasilitas pabrik di Pengaturan → Fasilitas."},
        {"key": "precursors", "ok": not any(p["status"] == "unclassified" for p in plan)
         and not any(p["method"] == "default" and p["see_dir"] + p["see_indir"] <= 0 for p in plan),
         "name": "Prekursor terklasifikasi", "ref": "Annex IV titik 3 & 4.1",
         "note": (f"{sum(1 for p in plan if p['status'] != 'excluded')} dihitung, "
                  f"{sum(1 for p in plan if p['status'] == 'excluded')} dikeluarkan." if plan else "Tidak ada material prekursor.")},
        {"key": "carbon_price", "ok": cp["status"] in ("none", "paid"), "name": "Harga karbon dinyatakan",
         "ref": "Pasal 9 · 10(5)(d)",
         "note": {"none": "Dinyatakan tidak ada (nol).", "paid": f"EUR {cp['paid_eur_total']:,.2f} dibayar."}.get(
             cp["status"], "Belum dinyatakan.")},
        {"key": "verification", "ok": ver["verified"], "name": "Diverifikasi verifikator terakreditasi",
         "ref": "Pasal 8(1)",
         "note": f"{ver['verifier_name']} · {ver['accreditation_id']}" if ver["verified"] else "Belum diverifikasi."},
        {"key": "grid_factor", "ok": "listrik" in act.excluded or not grid_factor_is_default(db, period.company_id),
         "name": "Faktor listrik resmi", "ref": "Annex IV · Default Values Act",
         "note": "Faktor listrik sudah diganti nilai resmi." if not grid_factor_is_default(db, period.company_id)
         else "Masih nilai awal 0,87 t CO2/MWh. Admin menggantinya di halaman Faktor emisi."},
        {"key": "calculation", "ok": bool(calc and (calc.result or {}).get("cbam") and not stale),
         "name": "Kalkulasi terbaru memuat batas CBAM", "ref": "Annex IV titik 3",
         "note": "Siap diekspor." if calc and not stale else "Jalankan kalkulasi ulang setelah perubahan data."},
    ]


def update_cbam_info(db: Session, period: ReportingPeriod, user: User, verification: dict, carbon_price: dict,
                     certificate: dict | None = None) -> dict:
    before = cbam_info(period)
    if carbon_price.get("status") != "paid":
        carbon_price = {**carbon_price, "entries": []}
    period.cbam_verification, period.cbam_carbon_price = verification, carbon_price
    if certificate is not None:
        period.cbam_certificate = certificate
    mark_changed(period)  # angka hasil kalkulasi memuat data ini → kalkulasi perlu dijalankan ulang
    audit.log(db, user, period.company_id, "period", period.id, "cbam_info",
              f"Data CBAM periode {period.year} diperbarui (verifikasi: {verification.get('status')}, "
              f"harga karbon: {carbon_price.get('status')})", before, cbam_info(period))
    db.commit()
    return cbam_info(period)
