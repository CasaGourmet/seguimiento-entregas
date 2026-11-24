"""Hora oficial (RN-19): se guarda en UTC y se muestra en ART, 24 h y dd/mm/aaaa.

ART (Argentina) es UTC-3 todo el año: no tiene horario de verano desde 2009, así que
se usa un desplazamiento fijo y no hace falta la base de zonas horarias del sistema.
"""

from datetime import UTC, datetime, timedelta, timezone

ART = timezone(timedelta(hours=-3), "ART")


def _exigir_zona(momento: datetime) -> None:
    if momento.tzinfo is None or momento.utcoffset() is None:
        raise ValueError("La fecha y hora necesita zona horaria (se guarda en UTC, RN-19)")


def ahora_utc() -> datetime:
    return datetime.now(UTC)


def a_utc(momento: datetime) -> datetime:
    """Convierte a UTC. Rechaza fechas sin zona horaria para no adivinar."""
    _exigir_zona(momento)
    return momento.astimezone(UTC)


def a_art(momento: datetime) -> datetime:
    """Convierte a hora de Argentina para mostrar."""
    _exigir_zona(momento)
    return momento.astimezone(ART)


def formatear_art(momento: datetime) -> str:
    """'19/11/2026 18:45': como se muestra en el panel (RN-19)."""
    return a_art(momento).strftime("%d/%m/%Y %H:%M")
