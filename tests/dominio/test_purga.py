"""TT-07: reglas puras de la purga a los 60 días (RN-18). Datos ficticios."""

from datetime import UTC, date, datetime, timedelta

import pytest

from seguimiento.dominio.purga import (
    DIAS_DE_RETENCION,
    debe_purgarse,
    fecha_de_corte,
    hoy_en_argentina,
)

HOY = date(2026, 12, 1)


def test_la_retencion_es_de_60_dias_como_la_busqueda() -> None:
    from seguimiento.dominio.busqueda import DIAS_HACIA_ATRAS

    assert DIAS_DE_RETENCION == DIAS_HACIA_ATRAS == 60


def test_el_corte_es_hoy_menos_60_dias() -> None:
    assert fecha_de_corte(HOY) == date(2026, 10, 2)


@pytest.mark.parametrize(
    ("dias", "se_purga"),
    [(0, False), (59, False), (60, False), (61, True), (62, True), (400, True)],
)
def test_borde_59_60_61_dias(dias: int, se_purga: bool) -> None:
    assert debe_purgarse(HOY - timedelta(days=dias), HOY) is se_purga


def test_una_ruta_futura_no_se_purga() -> None:
    assert debe_purgarse(HOY + timedelta(days=1), HOY) is False


def test_el_dia_de_la_purga_es_el_de_argentina_no_el_de_utc() -> None:
    # 02:45 ART del 02/12 son las 05:45 UTC del 02/12; a las 01:00 UTC del 02/12 en Argentina
    # todavía es 01/12 (22:00).
    assert hoy_en_argentina(datetime(2026, 12, 2, 5, 45, tzinfo=UTC)) == date(2026, 12, 2)
    assert hoy_en_argentina(datetime(2026, 12, 2, 1, 0, tzinfo=UTC)) == date(2026, 12, 1)


def test_el_resultado_se_puede_resumir_sin_datos_personales() -> None:
    from seguimiento.infra.servicio_purga import ResultadoPurga

    texto = ResultadoPurga(date(2026, 10, 2), 12, 5, simulada=False).resumen()
    assert "12 paradas" in texto
    assert "5 pedidos" in texto
    assert "02/10/2026" in texto
    assert "simulación" in ResultadoPurga(date(2026, 10, 2), 0, 0, simulada=True).resumen()
