"""RN-12 como función pura: qué parada debe quedar LLEGANDO."""

from seguimiento.dominio.entidades import EstadoParada
from seguimiento.dominio.proxima_parada import ParadaAbierta, cambios_llegando

E = EstadoParada


def _p(pid: int, orden: int, estado: EstadoParada) -> ParadaAbierta:
    return ParadaAbierta(pid, orden, estado)


def test_sin_paradas_no_hay_cambios() -> None:
    assert cambios_llegando([], None) == []


def test_a_al_salir_la_primera_abierta_pasa_a_llegando() -> None:
    paradas = [_p(10, 1, E.EN_CAMINO), _p(11, 2, E.EN_CAMINO)]
    assert cambios_llegando(paradas, None) == [(10, E.LLEGANDO)]


def test_a_la_primera_segun_orden_aunque_vengan_desordenadas() -> None:
    paradas = [_p(12, 3, E.EN_CAMINO), _p(10, 1, E.EN_CAMINO), _p(11, 2, E.EN_CAMINO)]
    assert cambios_llegando(paradas, None) == [(10, E.LLEGANDO)]


def test_b_elige_la_primera_abierta_con_orden_mayor_a_k() -> None:
    paradas = [
        _p(10, 1, E.ENTREGADA),
        _p(11, 2, E.EN_CAMINO),
        _p(12, 3, E.EN_CAMINO),
    ]
    assert cambios_llegando(paradas, 1) == [(11, E.LLEGANDO)]


def test_b_salta_las_cerradas_y_quitadas_posteriores() -> None:
    paradas = [
        _p(10, 1, E.ENTREGADA),
        _p(11, 2, E.QUITADA),
        _p(12, 3, E.NO_ENTREGADA),
        _p(13, 4, E.EN_CAMINO),
    ]
    assert cambios_llegando(paradas, 1) == [(13, E.LLEGANDO)]


def test_b_si_no_hay_mayores_elige_la_primera_abierta_con_orden_menor() -> None:
    paradas = [
        _p(10, 1, E.EN_CAMINO),
        _p(11, 2, E.EN_CAMINO),
        _p(12, 3, E.ENTREGADA),
    ]
    assert cambios_llegando(paradas, 3) == [(10, E.LLEGANDO)]


def test_b_si_no_queda_ninguna_abierta_no_hay_llegando() -> None:
    paradas = [_p(10, 1, E.ENTREGADA), _p(11, 2, E.NO_ENTREGADA)]
    assert cambios_llegando(paradas, 2) == []


def test_b_la_anterior_llegando_vuelve_a_en_camino() -> None:
    paradas = [
        _p(10, 1, E.EN_CAMINO),
        _p(11, 2, E.LLEGANDO),
        _p(12, 3, E.ENTREGADA),
    ]
    # k=3 → no hay mayores → la primera abierta es la 1; la 2 (LLEGANDO) vuelve a EN_CAMINO.
    assert cambios_llegando(paradas, 3) == [(11, E.EN_CAMINO), (10, E.LLEGANDO)]


def test_la_que_ya_esta_llegando_y_corresponde_no_genera_cambios() -> None:
    paradas = [_p(10, 1, E.ENTREGADA), _p(11, 2, E.LLEGANDO), _p(12, 3, E.EN_CAMINO)]
    assert cambios_llegando(paradas, 1) == []


def test_si_no_queda_ninguna_abierta_la_llegando_cerrada_no_existe() -> None:
    # Una parada QUITADA no cuenta como abierta: si era la única, no hay LLEGANDO.
    paradas = [_p(10, 1, E.QUITADA), _p(11, 2, E.ENTREGADA)]
    assert cambios_llegando(paradas, 2) == []


def test_las_programadas_no_cuentan_como_abiertas() -> None:
    # RN-12 vale en rutas EN_CAMINO; una PROGRAMADA suelta no se promueve.
    paradas = [_p(10, 1, E.PROGRAMADA), _p(11, 2, E.EN_CAMINO)]
    assert cambios_llegando(paradas, None) == [(11, E.LLEGANDO)]


def test_dos_llegando_se_corrige_dejando_una_sola() -> None:
    paradas = [_p(10, 1, E.LLEGANDO), _p(11, 2, E.LLEGANDO)]
    assert cambios_llegando(paradas, None) == [(11, E.EN_CAMINO)]
