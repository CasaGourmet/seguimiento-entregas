from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración leída de variables de entorno (o de .env en local)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Sin valor por defecto a propósito: si falta DATABASE_URL, la app no arranca
    # (evita caer en una contraseña conocida por olvido).
    database_url: str
    # La cookie de sesión viaja solo por https (RNF-20). Poner COOKIE_SEGURO=false únicamente
    # para probar en local sin https.
    cookie_seguro: bool = True

    # Dirección pública de la app: con ella se arman los links que se mandan por WhatsApp.
    base_publica: str = "http://localhost:8000"
    kommo_access_token: SecretStr = SecretStr("")
    # WhatsApp de consultas de Casa Gourmet: el botón "Escribinos por WhatsApp" de la página del
    # cliente (UX-03). Cualquier formato de teléfono argentino. Vacío o inválido = sin botón.
    whatsapp_consultas: str = ""
    # Cuántos proxies propios hay delante (Railway = 1). Sirve para saber la IP real de quien
    # llama (tope de peticiones, RNF-18). Con 0 se ignora X-Forwarded-For.
    proxies_de_confianza: int = 0
    # TT-08 (RNF-15): con un proxy delante, un pedido que llegó por http se redirige a https.
    # Solo actúa si BASE_PUBLICA empieza con https:// (si no, no sabe a dónde mandar).
    forzar_https: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
