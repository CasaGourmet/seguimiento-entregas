from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración leída de variables de entorno (o de .env en local)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Sin valor por defecto a propósito: si falta DATABASE_URL, la app no arranca
    # (evita caer en una contraseña conocida por olvido).
    database_url: str


@lru_cache
def get_settings() -> Settings:
    return Settings()
