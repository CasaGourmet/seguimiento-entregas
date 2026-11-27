"""HU-11: el repartidor deshace su última acción (SRS CU-15, RN-12 c, RN-20).

Reglas que se prueban (decisiones del 27/11):
- Se deshace una acción concreta, la que nombra su `id_accion`, y solo si es la última que pasó
  en la ruta: después de ella solo puede haber cambios automáticos (RN-12). Si el repartidor
  marcó otra parada o la oficina tocó la ruta, se rechaza y no cambia nada.
- Dentro de los 2 minutos (con 30 s de tolerancia), medidos con la hora de los dos toques.
- Una sola vez: no se deshace un deshacer ni la acción anterior a la deshecha.
"""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from seguimiento.dominio.entidades import (
    EstadoParada,
    EstadoRuta,
    MotivoNoEntrega,
    OrigenEvento,
)
from seguimiento.dominio.eventos import DeshacerNoPermitido
from seguimiento.dominio.recorrido import Recorrido

E = EstadoParada
O = OrigenEvento  # noqa: E741
INICIO = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def _t(segundos: int) -> datetime:
    return INICIO + timedelta(seconds=segundos)


def _ruta(ordenes=(1, 2, 3, 4)) -> Recorrido:
    r = Recorrido(date(2026, 11, 24))
    for orden in ordenes:
        r.alta(parada_id=orden * 10, orden=orden, recibido_en=_t(0))
    r.salir(O.PANEL, _t(1))
    return r


def _marcar(r: Recorrido, orden: int, segundos: int, hacia=E.ENTREGADA) -> UUID:
    clave = uuid4()
    motivo = MotivoNoEntrega.NO_HABIA_NADIE if hacia is E.NO_ENTREGADA else None
    r.cambiar(
        orden * 10,
        hacia,
        O.REPARTIDOR,
        _t(segundos),
        motivo=motivo,
        ocurrido_en=_t(segundos),
        id_accion=clave,
    )
    return clave


def _deshacer(r: Recorrido, orden: int, deshace: UUID, segundos: int) -> list:
    return r.deshacer(
        orden * 10, deshace, _t(segundos), ocurrido_en=_t(segundos), id_accion=uuid4()
    )


def _estados(r: Recorrido) -> dict[int, EstadoParada]:
    return {pid // 10: r.estado(pid) for pid in sorted(r.paradas)}


@pytest.mark.parametrize("hacia", [E.ENTREGADA, E.NO_ENTREGADA])
def test_deshacer_vuelve_a_en_camino_y_recalcula_llegando(hacia: EstadoParada) -> None:
    r = _ruta()
    clave = _marcar(r, 1, 60, hacia)
    assert _estados(r)[2] is E.LLEGANDO

    nuevos = _deshacer(r, 1, clave, 90)

    # RN-12 (c): sin otra cerrada, la primera abierta (la 1) vuelve a ser LLEGANDO.
    assert _estados(r) == {1: E.LLEGANDO, 2: E.EN_CAMINO, 3: E.EN_CAMINO, 4: E.EN_CAMINO}
    pedido = nuevos[0]
    assert (pedido.estado_anterior, pedido.estado_nuevo, pedido.origen) == (
        hacia,
        E.EN_CAMINO,
        O.REPARTIDOR,
    )
    assert {e.origen for e in nuevos[1:]} == {O.AUTOMATICO}


def test_deshacer_con_otra_cerrada_antes_usa_la_ultima_cerrada() -> None:
    r = _ruta()
    primera = _marcar(r, 1, 10)
    assert primera
    clave = _marcar(r, 2, 60)  # LLEGANDO = 3
    _deshacer(r, 2, clave, 100)
    assert _estados(r) == {1: E.ENTREGADA, 2: E.LLEGANDO, 3: E.EN_CAMINO, 4: E.EN_CAMINO}


def test_los_eventos_viejos_no_cambian_deshacer_agrega_eventos() -> None:
    r = _ruta()
    clave = _marcar(r, 1, 60)
    antes = list(r.eventos)
    _deshacer(r, 1, clave, 90)
    assert r.eventos[: len(antes)] == antes  # inmutables (§10.3): solo se agregan
    assert len(r.eventos) > len(antes)


def test_deshacer_la_ultima_parada_reabre_la_ruta() -> None:
    r = _ruta((1,))
    clave = _marcar(r, 1, 60)
    assert r.estado_ruta is EstadoRuta.CERRADA
    _deshacer(r, 1, clave, 90)
    assert r.estado_ruta is EstadoRuta.EN_CAMINO
    assert r.estado(10) is E.LLEGANDO


@pytest.mark.parametrize("segundos", [119, 120, 150])
def test_dentro_de_los_2_minutos_con_tolerancia_se_acepta(segundos: int) -> None:
    r = _ruta()
    clave = _marcar(r, 1, 0)
    _deshacer(r, 1, clave, segundos)
    assert r.estado(10) is E.LLEGANDO


def test_pasados_los_2_minutos_y_la_tolerancia_se_rechaza_sin_cambiar_nada() -> None:
    r = _ruta()
    clave = _marcar(r, 1, 0)
    antes = list(r.eventos)
    with pytest.raises(DeshacerNoPermitido, match="2 minutos"):
        _deshacer(r, 1, clave, 151)
    assert r.eventos == antes


def test_si_marco_otra_parada_despues_ya_no_puede_deshacer_la_anterior() -> None:
    r = _ruta()
    clave = _marcar(r, 1, 10)
    _marcar(r, 2, 20)
    antes = list(r.eventos)
    with pytest.raises(DeshacerNoPermitido, match="última"):
        _deshacer(r, 1, clave, 30)
    assert r.eventos == antes


def test_se_deshace_una_sola_vez() -> None:
    r = _ruta()
    clave = _marcar(r, 1, 10)
    _deshacer(r, 1, clave, 20)
    with pytest.raises(DeshacerNoPermitido):
        _deshacer(r, 1, clave, 30)  # la acción ya no es la última de la parada


def test_despues_de_deshacer_no_se_puede_deshacer_la_accion_anterior() -> None:
    r = _ruta()
    anterior = _marcar(r, 1, 10)
    clave = _marcar(r, 2, 20)
    _deshacer(r, 2, clave, 30)
    with pytest.raises(DeshacerNoPermitido, match="última"):
        _deshacer(r, 1, anterior, 40)


def test_marcar_de_nuevo_despues_de_deshacer_se_puede_deshacer_otra_vez() -> None:
    r = _ruta()
    clave = _marcar(r, 1, 10)
    _deshacer(r, 1, clave, 20)
    nueva = _marcar(r, 1, 30, E.NO_ENTREGADA)
    _deshacer(r, 1, nueva, 40)
    assert r.estado(10) is E.LLEGANDO


def test_si_la_oficina_corrigio_esa_parada_no_se_pisa() -> None:
    r = _ruta()
    clave = _marcar(r, 1, 10)
    r.cambiar(10, E.NO_ENTREGADA, O.PANEL, _t(20), motivo=MotivoNoEntrega.RECHAZO)
    antes = list(r.eventos)
    with pytest.raises(DeshacerNoPermitido, match="oficina"):
        _deshacer(r, 1, clave, 30)
    assert r.eventos == antes


def test_si_la_oficina_cerro_el_resto_en_tanda_no_se_reabre_la_ruta() -> None:
    r = _ruta()
    clave = _marcar(r, 1, 10)
    r.cerrar_resto(O.PANEL, _t(20))
    with pytest.raises(DeshacerNoPermitido, match="oficina"):
        _deshacer(r, 1, clave, 30)
    assert r.estado_ruta is EstadoRuta.CERRADA


def test_si_la_hoja_se_reimporto_despues_tampoco() -> None:
    r = _ruta()
    clave = _marcar(r, 1, 10)
    r.quitar(40, _t(20))
    with pytest.raises(DeshacerNoPermitido, match="oficina"):
        _deshacer(r, 1, clave, 30)


@pytest.mark.parametrize("clave", [None, "otra"])
def test_una_accion_que_no_esta_en_esa_parada_no_se_deshace(clave: str | None) -> None:
    r = _ruta()
    real = _marcar(r, 1, 10)
    buscada = uuid4() if clave is None else real
    orden = 1 if clave is None else 2
    with pytest.raises(DeshacerNoPermitido):
        _deshacer(r, orden, buscada, 20)


def test_no_se_deshace_una_accion_de_la_oficina() -> None:
    r = _ruta()
    clave = uuid4()
    r.cambiar(10, E.ENTREGADA, O.PANEL, _t(10), id_accion=clave)
    with pytest.raises(DeshacerNoPermitido):
        _deshacer(r, 1, clave, 20)


def test_parada_desconocida() -> None:
    r = _ruta()
    with pytest.raises(KeyError):
        _deshacer(r, 9, uuid4(), 10)
