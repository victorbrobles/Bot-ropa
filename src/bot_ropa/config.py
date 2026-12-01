from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    weather_provider: Literal["open_meteo", "demo"] = "open_meteo"
    weather_cache_minutes: int = 30
    open_meteo_api_key: str | None = None  # solo con plan comercial

    # Mi armario
    link_reads_daily_limit: int = 60  # enlaces de producto que cada usuario puede leer al día
    database_path: str = "data/vestia.db"
    photos_dir: str = "data/photos"
    secure_cookies: bool = False  # True en producción (HTTPS)

    # Acceso privado con usuario y contraseña (si se definen ambos)
    basic_auth_user: str | None = None
    basic_auth_password: str | None = None

    # IA (opcional). none: solo reglas · ollama: gratis en tu PC · anthropic: Claude por API (de pago)
    llm_provider: Literal["none", "ollama", "anthropic"] = "none"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:14b"
    anthropic_model: str = "claude-haiku-5-5"
    ai_daily_limit: int = 40  # recomendaciones con IA por usuario y día


@lru_cache
def get_settings() -> Settings:
    return Settings()
