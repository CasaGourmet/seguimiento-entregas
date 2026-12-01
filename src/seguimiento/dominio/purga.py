"""Purga de datos personales a los 60 días (TT-07; SRS RN-18, RF-34, RNF-24, CU-20).

Reglas puras, sin base de datos ni web (RNF-31): desde qué fecha de ruta se borra. La búsqueda
(CU-08) mira "los últimos 60 días" con la misma cuenta, así que no encuentra nada ya purgado.
"""

from datetime import date, datetime, timedelta

from seguimiento.dominio.tiempo import a_art

DIAS_DE_RETENCION = 60


def fecha_de_corte(hoy: date) -> date:
    """Primera fecha de ruta que TODAVÍA se conserva: hoy menos 60 días.

    Una ruta de esa fecha tiene 60 días y no se toca; una anterior tiene 61 o más y se purga.
    """
    return hoy - timedelta(days=DIAS_DE_RETENCION)


def hoy_en_argentina(ahora: datetime) -> date:
    """El día de la purga es el de Argentina (RN-19), no el de UTC."""
    return a_art(ahora).date()


def debe_purgarse(fecha_ruta: date, hoy: date) -> bool:
    """True si la parada de una ruta de `fecha_ruta` tiene 61 días o más al día `hoy`."""
    return fecha_ruta < fecha_de_corte(hoy)
