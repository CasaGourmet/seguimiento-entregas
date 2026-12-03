"""RN-12 bis: "Voy a esta". El repartidor elige a mano cuál es la parada LLEGANDO.

Reglas que se prueban (decisión de Toto del 02/12):
- El "Llegando" sigue siendo automático (RN-12). "Voy a esta" lo mueve a otra parada abierta.
- La anterior vuelve a EN_CAMINO con un evento AUTOMATICO que va antes: nunca hay dos LLEGANDO.
- La elección vale hasta que se cierra una parada; después manda otra vez el orden de la hoja.
- No traba el "Deshacer" de la última entrega.
"""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from seguimiento.dominio.entidades import EstadoParada, OrigenEvento
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.dominio.proxima_parada import ParadaAbierta, cambios_llegando
from seguimiento.dominio.recorrido import Recorrido

E = EstadoParada
O = OrigenEvento  # noqa: E741
INICIO = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def _t(segundos: int) -> datetime:
    return INICIO + timedelta(seconds=segundos)


def _ruta(ordenes=(1, 2, 3, 4), *, salir: bool = True) -> Recorrido:
    r = Recorrido(date(2026, 12, 2))
    for orden in ordenes:
        r.alta(parada_id=orden * 10, orden=orden, recibido_en=_t(0))
    if salir:
        r.salir(O.PANEL, _t(1))
    return r


def _voy(r: Recorrido, orden: int, segundos: int) -> list:
    return r.voy_a_esta(orden * 10, _t(segundos), ocurrido_en=_t(segundos), id_accion=uuid4())


def _entregar(r: Recorrido, orden: int, segundos: int) -> UUID:
    clave = uuid4()
    r.cambiar(
        orden * 10,
        E.ENTREGADA,
        O.REPARTIDOR,
        _t(segundos),
        ocurrido_en=_t(segundos),
        id_accion=clave,
    )
    return clave


def _estados(r: Recorrido) -> dict[int, EstadoParada]:
    return {pid // 10: r.estado(pid) for pid in sorted(r.paradas)}


def _llegando(r: Recorrido) -> list[int]:
    return [orden for orden, estado in _estados(r).items() if estado is E.LLEGANDO]


def test_preferida_abierta_gana_al_orden() -> None:
    paradas = [ParadaAbierta(10, 1, E.LLEGANDO), ParadaAbierta(30, 3, E.EN_CAMINO)]
    assert cambios_llegando(paradas, None, preferida=30) == [
        (10, E.EN_CAMINO),
        (30, E.LLEGANDO),
    ]


def test_preferida_cerrada_no_cuenta() -> None:
    paradas = [ParadaAbierta(10, 1, E.EN_CAMINO), ParadaAbierta(30, 3, E.ENTREGADA)]
    assert cambios_llegando(paradas, None, preferida=30) == [(10, E.LLEGANDO)]


def test_voy_a_esta_mueve_el_llegando_sin_dejar_dos() -> None:
    r = _ruta()
    assert _llegando(r) == [1]

    nuevos = _voy(r, 3, 60)

    assert _estados(r) == {1: E.EN_CAMINO, 2: E.EN_CAMINO, 3: E.LLEGANDO, 4: E.EN_CAMINO}
    # Primero la anterior vuelve a EN_CAMINO (sistema), después la elegida (repartidor).
    assert [(e.parada_id, e.estado_nuevo, e.origen) for e in nuevos] == [
        (10, E.EN_CAMINO, O.AUTOMATICO),
        (30, E.LLEGANDO, O.REPARTIDOR),
    ]


def test_voy_a_esta_sobre_la_que_ya_es_llegando_no_cambia_nada() -> None:
    r = _ruta()
    antes = len(r.eventos)
    assert _voy(r, 1, 60) == []
    assert len(r.eventos) == antes


def test_voy_a_esta_dos_veces_queda_la_ultima() -> None:
    r = _ruta()
    _voy(r, 3, 60)
    _voy(r, 4, 70)
    assert _llegando(r) == [4]


def test_la_eleccion_vale_hasta_que_cierra_otra_parada() -> None:
    r = _ruta()
    _voy(r, 3, 60)
    # Al cerrar otra parada (entregó la 2 de paso) vuelve a mandar el orden de la hoja:
    # la próxima es la primera abierta después de la cerrada.
    _entregar(r, 2, 90)
    assert _llegando(r) == [3]

    _entregar(r, 3, 120)
    assert _llegando(r) == [4]


def test_al_cerrar_la_elegida_sigue_el_orden_de_la_hoja() -> None:
    r = _ruta((1, 2, 3, 4, 5))
    _voy(r, 4, 60)
    _entregar(r, 4, 90)
    # RN-12: la primera abierta con orden mayor a la cerrada.
    assert _llegando(r) == [5]


def test_la_eleccion_se_respeta_si_otro_cambio_recalcula_rn12() -> None:
    r = _ruta()
    _voy(r, 3, 60)
    # Una reimportación que recalcula RN-12 no pisa lo que eligió el repartidor.
    assert r.reaplicar_llegando(_t(70)) == []
    assert _llegando(r) == [3]


def test_no_traba_el_deshacer_de_la_ultima_entrega() -> None:
    r = _ruta()
    clave = _entregar(r, 1, 60)
    assert _llegando(r) == [2]
    _voy(r, 4, 70)

    r.deshacer(10, clave, _t(90), ocurrido_en=_t(90), id_accion=uuid4())

    # La 1 vuelve a estar abierta y la elección de la 4 se respeta.
    assert _estados(r) == {1: E.EN_CAMINO, 2: E.EN_CAMINO, 3: E.EN_CAMINO, 4: E.LLEGANDO}


@pytest.mark.parametrize("cierre", [E.ENTREGADA, E.NO_ENTREGADA])
def test_no_se_elige_una_parada_cerrada(cierre: EstadoParada) -> None:
    from seguimiento.dominio.entidades import MotivoNoEntrega

    r = _ruta()
    motivo = MotivoNoEntrega.RECHAZO if cierre is E.NO_ENTREGADA else None
    r.cambiar(30, cierre, O.PANEL, _t(60), usuario_id=1, motivo=motivo)
    antes = _estados(r)
    with pytest.raises(TransicionInvalida):
        _voy(r, 3, 70)
    assert _estados(r) == antes


def test_sin_salir_no_se_puede_elegir() -> None:
    r = _ruta(salir=False)
    with pytest.raises(TransicionInvalida):
        _voy(r, 2, 60)
    assert set(_estados(r).values()) == {E.PROGRAMADA}
