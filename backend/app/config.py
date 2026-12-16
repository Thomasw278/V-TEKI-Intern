from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_SECRET = "ganti-dengan-string-acak-panjang"
# secret contoh dari kode & .env.example: siapa pun bisa membacanya, jadi tidak boleh dipakai
KNOWN_SECRETS = {DEFAULT_SECRET, "ganti-dengan-string-acak-minimal-32-karakter"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "KarbonLens API"
    # Format: mysql+pymysql://USER:PASSWORD@HOST:PORT/NAMA_DB?charset=utf8mb4
    database_url: str = "mysql+pymysql://karbon:karbon@localhost:3306/karbonlens?charset=utf8mb4"
    jwt_secret: str = "ganti-dengan-string-acak-panjang"
    # production → backend menolak berjalan dengan JWT secret bawaan atau yang terlalu pendek
    app_env: str = "development"
    # batas login gagal per email dan per alamat IP dalam jendela waktu (perlindungan tebak kata sandi)
    login_max_failures: int = 8        # per email
    login_max_failures_ip: int = 40    # per alamat IP
    login_window_minutes: int = 15
    jwt_expire_hours: int = 12
    storage_dir: Path = Path("./storage")
    max_upload_mb: int = 50
    # Pisahkan dengan koma, mis. "http://localhost:3000,http://127.0.0.1:3000"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    # Lokasi tesseract.exe bila tidak ada di PATH (Windows), mis. C:\\Program Files\\Tesseract-OCR\\tesseract.exe
    tesseract_cmd: str = ""

    @property
    def weak_secret(self) -> bool:
        return self.jwt_secret in KNOWN_SECRETS or len(self.jwt_secret) < 32

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
