"""Franja horaria de llegada (RN-10).

Las restricciones horarias del comentario ("antes de 12 hs") NO entran acá
(RN-11): la franja se calcula solo con la hora aproximada.
Funciones puras: sin base de datos ni web (RNF-31).
"""

from dataclasses import dataclass
from datetime import time

_PASO = 30  # minutos
_ANTES = 30  # inicio = hora - 30 min
_DESPUES = 90  # fin = hora + 90 min
_ULTIMO_MINUTO = 23 * 60 + 59


@dataclass(frozen=True)
class Franja:
    """Rango de llegada. Sin inicio ni fin significa "durante el día"."""

    inicio: time | None
    fin: time | None

    def __post_init__(self) -> None:
        if (self.inicio is None) != (self.fin is None):
            raise ValueError("la franja necesita inicio y fin, o ninguno de los dos")

    @property
    def texto(self) -> str:
        """Texto para el aviso (RN-16)."""
        if self.inicio is None or self.fin is None:
            return "durante el día"
        return f"entre las {self.inicio:%H:%M} y las {self.fin:%H:%M}"


def _redondear(minutos: int) -> int:
    """Múltiplo de 30 más cercano; los empates, hacia arriba."""
    return (minutos + _PASO // 2) // _PASO * _PASO


def _a_hora(minutos: int) -> time:
    minutos = max(0, min(minutos, _ULTIMO_MINUTO))
    return time(minutos // 60, minutos % 60)


def calcular_franja(hora_aproximada: time | None) -> Franja:
    """Franja de llegada según RN-10. Sin hora, "durante el día".

    Los segundos se ignoran. El fin se limita a 23:59 (la franja no pasa de día).
    """
    if hora_aproximada is None:
        return Franja(None, None)
    minutos = hora_aproximada.hour * 60 + hora_aproximada.minute
    return Franja(
        _a_hora(_redondear(minutos - _ANTES)),
        _a_hora(_redondear(minutos + _DESPUES)),
    )
