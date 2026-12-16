import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError

from . import models  # noqa: F401  (registrasi tabel)
from .config import get_settings
from .database import Base, SessionLocal, engine, ensure_columns, migrate_legacy
from .i18n import LanguageMiddleware
from .routers import admin, auth, company, documents, factors, messages, periods, public, superadmin
from .services.requirements import migrate_requirements
from .services.setup import ensure_all_company_factors, refresh_factor_sources, seed_document_types

logging.basicConfig(level=logging.INFO)
settings = get_settings()
if settings.tesseract_cmd:
    os.environ.setdefault("TESSERACT_CMD", settings.tesseract_cmd)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.weak_secret:
        msg = ("JWT_SECRET masih bawaan atau kurang dari 32 karakter: token login bisa dipalsukan. "
               "Isi JWT_SECRET di .env dengan string acak panjang (mis. python -c \"import secrets; print(secrets.token_urlsafe(48))\").")
        if settings.app_env.lower() == "production":
            raise RuntimeError(msg)
        logging.getLogger(__name__).warning(msg)
    # Membuat tabel bila belum ada + mengisi katalog 10 jenis dokumen
    Base.metadata.create_all(bind=engine)
    added = ensure_columns()
    if added:
        logging.getLogger(__name__).info("Kolom baru ditambahkan: %s", ", ".join(added))
    migrated = migrate_legacy()
    if migrated:
        logging.getLogger(__name__).info("Migrasi skema peran: %s", "; ".join(migrated))
    with SessionLocal() as db:
        seed_document_types(db)
        if added_factors := ensure_all_company_factors(db):
            logging.getLogger(__name__).info("Faktor emisi bawaan baru dipasang: %d baris", added_factors)
        if refreshed := refresh_factor_sources(db):
            logging.getLogger(__name__).info("Sumber faktor emisi bawaan diperbarui: %d baris", refreshed)
        for msg in migrate_requirements(db):
            logging.getLogger(__name__).info("Migrasi kebutuhan dokumen: %s", msg)
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="API perhitungan emisi tertanam produk (metodologi gaya CBAM) dari 10 kategori dokumen.",
    lifespan=lifespan,
)
# Terjemahan respons JSON (Accept-Language: en). Ditambahkan sebelum CORS agar CORS menjadi lapisan terluar.
app.add_middleware(LanguageMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

for r in (auth.router, company.router, periods.router, documents.router, factors.router, admin.router, superadmin.router, public.router,
          messages.router):
    app.include_router(r)


# Penolakan database atas masukan pengguna → 4xx yang jelas. Tanpa ini jawabannya 500 tanpa header CORS,
# sehingga browser menampilkan "tidak bisa terhubung ke server".
@app.exception_handler(IntegrityError)
def _conflict(request: Request, exc: IntegrityError):
    logging.getLogger(__name__).warning("Bentrok data di %s %s: %s", request.method, request.url.path, exc.orig)
    return JSONResponse({"detail": "Data ini bentrok dengan data yang sudah tersimpan. Muat ulang halaman lalu coba lagi."}, 409)


@app.exception_handler(DataError)
def _out_of_range(request: Request, exc: DataError):
    logging.getLogger(__name__).warning("Nilai ditolak database di %s %s: %s", request.method, request.url.path, exc.orig)
    return JSONResponse({"detail": "Ada nilai yang terlalu besar atau terlalu panjang. Periksa lagi isian Anda."}, 422)


@app.get("/api/health", tags=["sistem"])
def health():
    return {"status": "ok"}
