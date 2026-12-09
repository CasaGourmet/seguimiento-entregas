"""Link del repartidor (HU-06; SRS RN-15, RN-17, CU-06). Reglas puras, sin base de datos."""

import secrets
from datetime import UTC, date, datetime, time
from urllib.parse import quote

from seguimiento.dominio.tiempo import ART

# 16 bytes = 128 bits; en base64url ocupan 22 caracteres (RN-15).
BYTES_TOKEN = 16


def generar_token() -> str:
    """Token aleatorio de 128 bits en base64url, del generador seguro del sistema."""
    return secrets.token_urlsafe(BYTES_TOKEN)


def vencimiento_repartidor(fecha_ruta: date) -> datetime:
    """El link del repartidor vence a las 23:59:59 ART del día de la ruta (RN-15), en UTC."""
    return datetime.combine(fecha_ruta, time(23, 59, 59), tzinfo=ART).astimezone(UTC)


def link_vigente(vence_en: datetime | None, revocado_en: datetime | None, ahora: datetime) -> bool:
    """Vigente si no se revocó y no pasó su vencimiento (hasta el último segundo inclusive)."""
    if revocado_en is not None and revocado_en <= ahora:
        return False
    return vence_en is None or ahora <= vence_en


def url_repartidor(base_publica: str, token: str) -> str:
    return f"{base_publica.rstrip('/')}/r/{token}"


def texto_repartidor(repartidor: str, entregas: int, url: str) -> str:
    """Mensaje de RN-17 (texto aprobado por Alejo el 19/11/2026, D5)."""
    cantidad = f"{entregas} entrega" if entregas == 1 else f"{entregas} entregas"
    return (
        f"Hola {repartidor}, esta es tu ruta de hoy ({cantidad}): {url}. "
        "Tocá Entregado o No entregado en cada parada. Si te quedás sin señal, igual funciona."
    )


def url_whatsapp(texto: str) -> str:
    """WhatsApp Web sin número: el usuario elige el contacto (CU-06).

    Va directo a web.whatsapp.com y no a wa.me: wa.me abre la app de WhatsApp instalada en la PC
    (WhatsApp Desktop), que no es el WhatsApp de Casa Gourmet (pedido de Toto, 09/12/2026).
    """
    return f"https://web.whatsapp.com/send?text={quote(texto, safe='')}"
