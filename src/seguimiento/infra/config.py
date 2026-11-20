from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración leída de variables de entorno (o de .env en local)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = (
        "postgresql+psycopg://seguimiento:cambiar-en-local@localhost:5432/seguimiento"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
