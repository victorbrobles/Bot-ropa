from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    weather_provider: Literal["open_meteo", "demo"] = "open_meteo"
    weather_cache_minutes: int = 30
    open_meteo_api_key: str | None = None  # solo con plan comercial
    # URL pública de la app: la piden MET Norway y OpenStreetMap como contacto en el User-Agent.
    app_url: str = Field("", validation_alias=AliasChoices("APP_URL", "RENDER_EXTERNAL_URL"))

    # Mi armario
    link_reads_daily_limit: int = 60  # enlaces de producto que cada usuario puede leer al día
    database_path: str = "data/vestia.db"
    photos_dir: str = "data/photos"
    # Producción con Supabase: Postgres para los datos y Storage para las fotos
    database_url: str | None = None  # postgresql://... (si no, se usa el fichero SQLite de database_path)
    supabase_url: str | None = None  # https://<proyecto>.supabase.co
    supabase_service_key: str | None = None  # clave secreta (service_role): solo en el servidor
    supabase_bucket: str = "vestia-fotos"
    secure_cookies: bool = False  # True en producción (HTTPS)

    # Cuentas de usuario: cada uno ve solo sus datos
    require_login: bool = True
    registration_code: str | None = None  # si se define, hace falta para crear una cuenta (invitación)

    # Acceso privado con usuario y contraseña (si se definen ambos)
    basic_auth_user: str | None = None
    basic_auth_password: str | None = None

    # IA (opcional). none: solo reglas · ollama: gratis en tu PC · anthropic: Claude por API (de pago)
    llm_provider: Literal["none", "ollama", "anthropic"] = "none"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:14b"
    ollama_vision_model: str | None = None  # para identificar prendas por foto, p. ej. qwen2.5vl:7b
    anthropic_model: str = "claude-haiku-5-5"
    # Modelo superior para explorar marcas (más exhaustivo y variado). Vacío = el mismo de siempre.
    anthropic_explore_model: str = "claude-sonnet-5-5"
    ai_daily_limit: int = 40  # recomendaciones con IA por usuario y día


@lru_cache
def get_settings() -> Settings:
    return Settings()
