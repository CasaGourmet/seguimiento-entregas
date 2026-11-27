"""CU-03: lo que el motor de la ruta hace al reimportar (quitar, reaparecer, altas, RN-12)."""

from datetime import UTC, date, datetime

import pytest

from seguimiento.dominio.entidades import EstadoParada, EstadoRuta, OrigenEvento
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.dominio.recorrido import Recorrido

E = EstadoParada
AHORA = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)


def ruta_con(n: int, *, salio: bool) -> Recorrido:
    r = Recorrido(date(2026, 11, 27))
    for i in range(1, n + 1):
        r.alta(i, i, AHORA)
    if salio:
        r.salir(OrigenEvento.PANEL, AHORA)
    return r


def test_quitar_pasa_la_parada_a_quitada_con_origen_importacion() -> None:
    r = ruta_con(3, salio=False)
    evento = r.quitar(2, AHORA)
    assert (evento.estado_anterior, evento.estado_nuevo) == (E.PROGRAMADA, E.QUITADA)
    assert evento.origen is OrigenEvento.IMPORTACION
    assert r.estado(2) is E.QUITADA


def test_no_se_puede_quitar_una_entregada() -> None:
    r = ruta_con(2, salio=True)
    r.cambiar(1, E.ENTREGADA, OrigenEvento.PANEL, AHORA)
    with pytest.raises(TransicionInvalida):
        r.quitar(1, AHORA)


def test_quitar_la_que_esta_llegando_pasa_la_llegada_a_la_siguiente() -> None:
    r = ruta_con(3, salio=True)
    assert r.estado(1) is E.LLEGANDO
    nuevos = [r.quitar(1, AHORA), *r.reaplicar_llegando(AHORA)]
    assert r.estado(2) is E.LLEGANDO
    assert nuevos[-1].origen is OrigenEvento.AUTOMATICO


def test_reaparecer_antes_de_salir_vuelve_a_programada() -> None:
    r = ruta_con(2, salio=False)
    r.quitar(1, AHORA)
    r.reaparecer(1, AHORA)
    assert r.estado(1) is E.PROGRAMADA


def test_reaparecer_con_la_ruta_en_camino_vuelve_a_en_camino() -> None:
    r = ruta_con(2, salio=True)
    r.quitar(2, AHORA)
    r.reaparecer(2, AHORA)
    assert r.estado(2) is E.EN_CAMINO


def test_alta_en_ruta_que_salio_queda_en_camino() -> None:
    r = ruta_con(2, salio=True)
    eventos = r.alta_reimportada(9, 3, AHORA)
    assert [(e.estado_anterior, e.estado_nuevo) for e in eventos] == [
        (None, E.PROGRAMADA),
        (E.PROGRAMADA, E.EN_CAMINO),
    ]
    assert {e.origen for e in eventos} == {OrigenEvento.IMPORTACION}


def test_alta_en_ruta_que_no_salio_queda_programada() -> None:
    r = ruta_con(2, salio=False)
    assert len(r.alta_reimportada(9, 3, AHORA)) == 1
    assert r.estado(9) is E.PROGRAMADA


def test_reordenar_mueve_la_llegada_a_la_primera_abierta() -> None:
    r = ruta_con(3, salio=True)
    r.reordenar({1: 3, 2: 1, 3: 2})
    nuevos = r.reaplicar_llegando(AHORA)
    assert r.estado(2) is E.LLEGANDO and r.estado(1) is E.EN_CAMINO
    assert len(nuevos) == 2


def test_reordenar_no_acepta_numeros_repetidos() -> None:
    r = ruta_con(2, salio=False)
    with pytest.raises(ValueError, match="repite"):
        r.reordenar({1: 2})


def test_quitar_todo_en_una_ruta_que_salio_la_cierra() -> None:
    r = ruta_con(2, salio=True)
    r.quitar(1, AHORA)
    r.quitar(2, AHORA)
    assert r.estado_ruta is EstadoRuta.CERRADA


def test_un_evento_sin_cambio_de_estado_no_forma_parte_del_recorrido() -> None:
    r = ruta_con(2, salio=True)
    guardados = list(r.eventos)
    # Constancia de cambio de datos (CU-03): mismo estado antes y después.
    from dataclasses import replace

    constancia = replace(
        guardados[-1],
        parada_id=2,
        estado_anterior=r.estado(2),
        estado_nuevo=r.estado(2),
        origen=OrigenEvento.IMPORTACION,
    )
    r2 = Recorrido.reconstruir(r.fecha_ruta, r.paradas, [*guardados, constancia], salio=True)
    assert r2.eventos == guardados
    assert r2.estado(2) is r.estado(2)
