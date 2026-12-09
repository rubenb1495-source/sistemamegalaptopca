from __future__ import annotations

import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


DIRECTORIO_BASE = Path(__file__).resolve().parent.parent
RUTA_SQLITE_LOCAL = DIRECTORIO_BASE / "datos" / "megalaptop_desarrollo.db"


def normalizar_url_base_datos(url: str) -> str:
    """Convierte URLs de Vercel Postgres / Neon al formato SQLAlchemy + psycopg."""
    url_limpia = url.strip()
    if url_limpia.startswith("postgres://"):
        return url_limpia.replace("postgres://", "postgresql+psycopg://", 1)
    if url_limpia.startswith("postgresql://") and "+psycopg" not in url_limpia:
        return url_limpia.replace("postgresql://", "postgresql+psycopg://", 1)
    return url_limpia


class Configuracion(BaseSettings):
    """Configuración centralizada del backend MegaLaptop C.A. (local y Vercel)."""

    model_config = SettingsConfigDict(
        env_file=(str(DIRECTORIO_BASE / ".env"), str(DIRECTORIO_BASE.parent / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    NOMBRE_APP: str = "Sistema Administrativo MegaLaptop C.A. - API"
    ENTORNO: str = "desarrollo"

    # Base de datos (soporta Vercel Postgres / Neon / VPS)
    URL_BASE_DATOS: str = ""
    POSTGRES_URL: str = ""

    # Seguridad JWT (soporta JWT_SECRET y SECRETO_JWT)
    JWT_SECRET: str = ""
    SECRETO_JWT: str = "megalaptop-admin-dev-secreto-cambiar-en-produccion-2026"
    ALGORITMO_JWT: str = "HS256"
    EXPIRACION_JWT_HORAS: int = 12

    # CORS (soporta CORS_ORIGINS y ORIGENES_CORS)
    CORS_ORIGINS: str = ""
    ORIGENES_CORS: str = "http://localhost:3000,http://127.0.0.1:3000"

    # URL del frontend web (para mensajes de credenciales / enlaces)
    APP_WEB_URL: str = "http://localhost:3000"

    # Zona horaria oficial de Venezuela (UTC-4)
    ZONA_HORARIA: str = "America/Caracas"

    # Google Identity Services / OAuth 2.0
    GOOGLE_CLIENT_ID: str = ""

    # Acceso seguro de Propietario/Creador sin contraseña (Passkey + Google + Magic Link)
    CREATOR_EMAIL: str = ""
    RP_ID: str = ""
    RP_ORIGIN: str = ""
    RP_NAME: str = "MegaLaptop C.A."

    # Proveedores de correo para Magic Link (Resend o SMTP)
    RESEND_API_KEY: str = ""
    EMAIL_FROM: str = "MegaLaptop C.A. <no-reply@megalaptop-web.vercel.app>"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASS: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""

    @property
    def url_frontend_efectiva(self) -> str:
        raw = (self.APP_WEB_URL or os.getenv("APP_WEB_URL", "")).strip().rstrip("/")
        if self.es_vercel_serverless:
            if not raw or "localhost" in raw or "127.0.0.1" in raw or "megalaptop-admin-web" in raw:
                return "https://megalaptop-web.vercel.app"
            return raw
        if raw and "megalaptop-admin-web" not in raw:
            return raw
        return "http://localhost:3000"

    @property
    def creator_email_efectivo(self) -> str:
        return (self.CREATOR_EMAIL or os.getenv("CREATOR_EMAIL", "")).strip().lower()

    @property
    def rp_origin_efectivo(self) -> str:
        raw = (self.RP_ORIGIN or os.getenv("RP_ORIGIN", "")).strip().rstrip("/")
        if raw:
            return raw
        if self.es_vercel_serverless:
            return self.url_frontend_efectiva
        return "http://localhost:3000"

    @property
    def rp_id_efectivo(self) -> str:
        raw = (self.RP_ID or os.getenv("RP_ID", "")).strip()
        if raw:
            return raw
        from urllib.parse import urlparse

        host = (urlparse(self.rp_origin_efectivo).hostname or "").strip()
        return host or "localhost"

    @property
    def google_client_id_efectivo(self) -> str:
        return (self.GOOGLE_CLIENT_ID or os.getenv("GOOGLE_CLIENT_ID", "")).strip()

    @property
    def es_vercel_serverless(self) -> bool:
        return os.getenv("VERCEL") == "1" or bool(os.getenv("VERCEL_ENV"))

    @property
    def url_sqlalchemy(self) -> str:
        url_remota = self.POSTGRES_URL or self.URL_BASE_DATOS or os.getenv("DATABASE_URL", "")
        if url_remota:
            return normalizar_url_base_datos(url_remota)
        RUTA_SQLITE_LOCAL.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{RUTA_SQLITE_LOCAL.as_posix()}"

    @property
    def secreto_jwt_efectivo(self) -> str:
        return self.JWT_SECRET.strip() or self.SECRETO_JWT.strip()

    @property
    def lista_origenes_cors(self) -> list[str]:
        crudo = self.CORS_ORIGINS.strip() or self.ORIGENES_CORS.strip()
        return [origen.strip().rstrip("/") for origen in crudo.split(",") if origen.strip()]


configuracion = Configuracion()
