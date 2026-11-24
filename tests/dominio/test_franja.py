"""RN-10 / RN-11: franja horaria de llegada."""

from datetime import time

import pytest

from seguimiento.dominio.franja import Franja, calcular_franja


@pytest.mark.parametrize(
    ("hora", "inicio", "fin"),
    [
        (time(10, 50), time(10, 30), time(12, 30)),  # ejemplo del SRS
        (time(9, 40), time(9, 0), time(11, 0)),
        (time(16, 30), time(16, 0), time(18, 0)),
        (time(10, 45), time(10, 30), time(12, 30)),  # empate hacia arriba
        (time(10, 15), time(10, 0), time(12, 0)),  # empate: 9:45 -> 10:00
        (time(12, 0), time(11, 30), time(13, 30)),
    ],
)
def test_franja_con_hora(hora: time, inicio: time, fin: time) -> None:
    assert calcular_franja(hora) == Franja(inicio, fin)


def test_redondeo_empate_hacia_arriba_en_el_fin() -> None:
    # 9:45 + 90 min = 11:15 -> empate entre 11:00 y 11:30 -> 11:30
    assert calcular_franja(time(9, 45)) == Franja(time(9, 30), time(11, 30))


def test_sin_hora_es_durante_el_dia() -> None:
    franja = calcular_franja(None)
    assert franja == Franja(None, None)
    assert franja.texto == "durante el día"


def test_texto_con_hora() -> None:
    assert calcular_franja(time(10, 50)).texto == "entre las 10:30 y las 12:30"
    assert calcular_franja(time(9, 40)).texto == "entre las 09:00 y las 11:00"


def test_los_segundos_se_ignoran() -> None:
    assert calcular_franja(time(10, 50, 59)) == calcular_franja(time(10, 50))


def test_limites_del_dia() -> None:
    assert calcular_franja(time(0, 10)).inicio == time(0, 0)
    assert calcular_franja(time(23, 30)).fin == time(23, 59)


def test_franja_incompleta_es_invalida() -> None:
    with pytest.raises(ValueError):
        Franja(time(10, 0), None)
