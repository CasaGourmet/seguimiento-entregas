"""RN-19: todo se guarda en UTC y se muestra en ART (24 h, dd/mm/aaaa)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from seguimiento.dominio.tiempo import ART, a_art, a_utc, ahora_utc, formatear_art


def test_art_es_utc_menos_3() -> None:
    assert ART.utcoffset(None) == timedelta(hours=-3)


def test_a_utc_convierte_desde_art() -> None:
    local = datetime(2026, 11, 19, 9, 30, tzinfo=ART)
    assert a_utc(local) == datetime(2026, 11, 19, 12, 30, tzinfo=UTC)
    assert a_utc(local).tzinfo is UTC


def test_a_utc_rechaza_fechas_sin_zona() -> None:
    with pytest.raises(ValueError, match="zona horaria"):
        a_utc(datetime(2026, 11, 19, 9, 30))


def test_a_art_convierte_desde_utc_y_cruza_la_medianoche() -> None:
    assert a_art(datetime(2026, 11, 20, 1, 5, tzinfo=UTC)) == datetime(
        2026, 11, 19, 22, 5, tzinfo=ART
    )


def test_a_art_rechaza_fechas_sin_zona() -> None:
    with pytest.raises(ValueError, match="zona horaria"):
        a_art(datetime(2026, 11, 19, 9, 30))


def test_formatear_art_usa_24_horas_y_dia_mes_anio() -> None:
    momento = datetime(2026, 11, 19, 21, 45, tzinfo=UTC)  # 18:45 ART
    assert formatear_art(momento) == "19/11/2026 18:45"


def test_formatear_art_acepta_otra_zona_de_entrada() -> None:
    otra = timezone(timedelta(hours=2))
    assert formatear_art(datetime(2026, 11, 19, 3, 0, tzinfo=otra)) == "18/11/2026 22:00"


def test_ahora_utc_tiene_zona_utc() -> None:
    assert ahora_utc().tzinfo is UTC
