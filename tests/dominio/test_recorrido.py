"""Motor completo de una ruta: transiciones + eventos + RN-12 (SRS §10, RN-12, RN-20)."""

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise, permutations

import pytest

from seguimiento.dominio.entidades import (
    EstadoParada,
    EstadoRuta,
    MotivoNoEntrega,
    OrigenEvento,
)
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.dominio.recorrido import NadaParaCerrar, Recorrido

E = EstadoParada
O = OrigenEvento  # noqa: E741
INICIO = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


class Reloj:
    def __init__(self) -> None:
        self.ahora = INICIO

    def __call__(self) -> datetime:
        self.ahora += timedelta(seconds=30)
        return self.ahora


def _ruta(ordenes=(1, 2, 3, 4)) -> tuple[Recorrido, Reloj]:
    reloj = Reloj()
    recorrido = Recorrido(date(2026, 11, 24))
    for orden in ordenes:
        recorrido.alta(parada_id=orden * 10, orden=orden, recibido_en=reloj())
    return recorrido, reloj


def _estados(r: Recorrido) -> dict[int, EstadoParada]:
    return {orden: r.estado(orden * 10) for orden in (1, 2, 3, 4) if orden * 10 in r.paradas}


def _llegando(r: Recorrido) -> list[int]:
    return [pid for pid in r.paradas if r.estado(pid) is E.LLEGANDO]


def _entregar(r, reloj, orden, origen=O.REPARTIDOR):
    return r.cambiar(orden * 10, E.ENTREGADA, origen, reloj())


def test_alta_crea_parada_programada_con_evento_de_importacion() -> None:
    r, _ = _ruta((1,))
    assert r.estado(10) is E.PROGRAMADA
    (evento,) = r.eventos
    assert (evento.estado_anterior, evento.estado_nuevo) == (None, E.PROGRAMADA)
    assert evento.origen is O.IMPORTACION


def test_alta_repetida_se_rechaza() -> None:
    r, reloj = _ruta((1,))
    with pytest.raises(ValueError, match="ya existe"):
        r.alta(parada_id=10, orden=2, recibido_en=reloj())


def test_orden_repetido_se_rechaza() -> None:
    r, reloj = _ruta((1,))
    with pytest.raises(ValueError, match="orden"):
        r.alta(parada_id=99, orden=1, recibido_en=reloj())


def test_parada_inexistente_se_rechaza() -> None:
    r, reloj = _ruta((1,))
    with pytest.raises(KeyError):
        r.cambiar(999, E.ENTREGADA, O.PANEL, reloj())


def test_salida_pasa_todas_a_en_camino_y_la_primera_a_llegando() -> None:
    r, reloj = _ruta()
    assert r.estado_ruta is EstadoRuta.PROGRAMADA
    r.salir(O.PANEL, reloj())
    assert _estados(r) == {1: E.LLEGANDO, 2: E.EN_CAMINO, 3: E.EN_CAMINO, 4: E.EN_CAMINO}
    assert r.estado_ruta is EstadoRuta.EN_CAMINO


def test_salida_genera_un_evento_por_cambio_con_su_origen() -> None:
    r, reloj = _ruta((1, 2))
    antes = len(r.eventos)
    nuevos = r.salir(O.PANEL, reloj())
    assert len(r.eventos) == antes + len(nuevos) == antes + 3
    resumen = [(e.parada_id, e.estado_nuevo, e.origen) for e in nuevos]
    assert resumen == [
        (10, E.EN_CAMINO, O.PANEL),
        (20, E.EN_CAMINO, O.PANEL),
        (10, E.LLEGANDO, O.AUTOMATICO),
    ]


def test_salida_no_se_puede_repetir() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    with pytest.raises(ValueError, match="salió"):
        r.salir(O.PANEL, reloj())


def test_salida_automatica_es_valida_pero_la_del_repartidor_no() -> None:
    r, reloj = _ruta((1,))
    with pytest.raises(TransicionInvalida):
        r.salir(O.REPARTIDOR, reloj())
    r.salir(O.AUTOMATICO, reloj())
    assert r.estado(10) is E.LLEGANDO


def test_rn12_al_entregar_la_llegando_pasa_la_siguiente() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    assert _estados(r) == {1: E.ENTREGADA, 2: E.LLEGANDO, 3: E.EN_CAMINO, 4: E.EN_CAMINO}


def test_rn12_los_eventos_automaticos_van_con_origen_automatico_y_en_orden() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    nuevos = _entregar(r, reloj, 1)
    assert [(e.parada_id, e.estado_anterior, e.estado_nuevo, e.origen) for e in nuevos] == [
        (10, E.LLEGANDO, E.ENTREGADA, O.REPARTIDOR),
        (20, E.EN_CAMINO, E.LLEGANDO, O.AUTOMATICO),
    ]


def test_rn12_no_entregada_tambien_avanza() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    r.cambiar(10, E.NO_ENTREGADA, O.REPARTIDOR, reloj(), motivo=MotivoNoEntrega.RECHAZO)
    assert r.estado(20) is E.LLEGANDO


def test_rn12_cerrar_una_que_no_es_la_llegando_la_deja_igual() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 3)
    # k=3: primera abierta con orden>3 es la 4 → LLEGANDO pasa de la 1 a la 4.
    assert _estados(r) == {1: E.EN_CAMINO, 2: E.EN_CAMINO, 3: E.ENTREGADA, 4: E.LLEGANDO}
    assert len(_llegando(r)) == 1


def test_rn12_al_cerrar_la_ultima_vuelve_a_la_primera_abierta_anterior() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 4)
    assert _estados(r) == {1: E.LLEGANDO, 2: E.EN_CAMINO, 3: E.EN_CAMINO, 4: E.ENTREGADA}


def test_rn12_sin_abiertas_no_queda_llegando_y_la_ruta_se_cierra() -> None:
    r, reloj = _ruta((1, 2))
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    _entregar(r, reloj, 2)
    assert _llegando(r) == []
    assert r.estado_ruta is EstadoRuta.CERRADA


def test_rn12_cierra_la_ruta_solo_cuando_no_queda_en_camino_ni_llegando() -> None:
    r, reloj = _ruta((1, 2))
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    assert r.estado_ruta is EstadoRuta.EN_CAMINO


@pytest.mark.parametrize("secuencia", list(permutations([1, 2, 3, 4])))
def test_rn12_con_cualquier_orden_de_entrega_hay_una_sola_llegando_y_es_la_correcta(
    secuencia,
) -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    for orden in secuencia:
        _entregar(r, reloj, orden)
        abiertas = [o for o, est in _estados(r).items() if est in (E.EN_CAMINO, E.LLEGANDO)]
        llegando = [o for o, est in _estados(r).items() if est is E.LLEGANDO]
        assert len(llegando) == (1 if abiertas else 0)
        if abiertas:
            mayores = [o for o in abiertas if o > orden]
            esperado = min(mayores) if mayores else min(abiertas)
            assert llegando == [esperado]
    assert r.estado_ruta is EstadoRuta.CERRADA


def test_rn12_con_paradas_quitadas_las_salta() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    r.cambiar(20, E.QUITADA, O.IMPORTACION, reloj())
    _entregar(r, reloj, 1)
    assert _estados(r) == {1: E.ENTREGADA, 2: E.QUITADA, 3: E.LLEGANDO, 4: E.EN_CAMINO}


def test_rn12_quitar_la_parada_llegando_pasa_la_siguiente_abierta() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    r.cambiar(10, E.QUITADA, O.IMPORTACION, reloj())
    assert _estados(r) == {1: E.QUITADA, 2: E.LLEGANDO, 3: E.EN_CAMINO, 4: E.EN_CAMINO}


def test_rn12_quitar_todas_las_abiertas_no_deja_llegando_y_cierra_la_ruta() -> None:
    r, reloj = _ruta((1, 2))
    r.salir(O.PANEL, reloj())
    for orden in (1, 2):
        r.cambiar(orden * 10, E.QUITADA, O.IMPORTACION, reloj())
    assert _llegando(r) == []
    assert r.estado_ruta is EstadoRuta.CERRADA


def test_rn12_una_quitada_que_reaparece_en_camino_compite_por_llegando() -> None:
    r, reloj = _ruta((1, 2, 3))
    r.salir(O.PANEL, reloj())
    r.cambiar(10, E.QUITADA, O.IMPORTACION, reloj())  # LLEGANDO pasa a la 2
    r.cambiar(10, E.EN_CAMINO, O.IMPORTACION, reloj())  # reaparece
    # No hay parada cerrada: k=None → la primera abierta (la 1) pasa a ser LLEGANDO.
    assert _estados(r) == {1: E.LLEGANDO, 2: E.EN_CAMINO, 3: E.EN_CAMINO}


def test_rn12_deshacer_recalcula_con_la_ultima_cerrada() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    _entregar(r, reloj, 2)  # LLEGANDO = 3
    r.cambiar(20, E.EN_CAMINO, O.REPARTIDOR, reloj())  # deshace la 2
    # Última cerrada restante = 1; primera abierta con orden>1 es la 2.
    assert _estados(r) == {1: E.ENTREGADA, 2: E.LLEGANDO, 3: E.EN_CAMINO, 4: E.EN_CAMINO}


def test_rn12_deshacer_la_unica_cerrada_vuelve_a_la_primera_abierta() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    r.cambiar(10, E.EN_CAMINO, O.PANEL, reloj())
    assert _estados(r) == {1: E.LLEGANDO, 2: E.EN_CAMINO, 3: E.EN_CAMINO, 4: E.EN_CAMINO}


def test_rn12_deshacer_con_cierres_fuera_de_orden_usa_la_ultima_cerrada_en_el_tiempo() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 3)
    _entregar(r, reloj, 1)  # última cerrada en el tiempo: la 1 → LLEGANDO = 2
    _entregar(r, reloj, 2)  # última cerrada: la 2 → LLEGANDO = 4 (3 ya cerrada)
    r.cambiar(20, E.EN_CAMINO, O.PANEL, reloj())  # deshace la 2; última cerrada: la 1
    assert _estados(r) == {1: E.ENTREGADA, 2: E.LLEGANDO, 3: E.ENTREGADA, 4: E.EN_CAMINO}


def test_rn12_deshacer_reabre_la_ruta_cerrada() -> None:
    r, reloj = _ruta((1,))
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    assert r.estado_ruta is EstadoRuta.CERRADA
    r.cambiar(10, E.EN_CAMINO, O.PANEL, reloj())
    assert r.estado_ruta is EstadoRuta.EN_CAMINO
    assert r.estado(10) is E.LLEGANDO


def test_nadie_puede_forzar_llegando_a_mano() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    with pytest.raises(TransicionInvalida):
        r.cambiar(20, E.LLEGANDO, O.PANEL, reloj())
    assert r.estado(20) is E.EN_CAMINO


def test_transicion_invalida_no_cambia_nada() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    antes = list(r.eventos)
    with pytest.raises(TransicionInvalida):
        r.cambiar(20, E.PROGRAMADA, O.PANEL, reloj())
    assert r.eventos == antes


def test_cambio_invalido_en_ruta_programada_se_rechaza() -> None:
    r, reloj = _ruta()
    with pytest.raises(TransicionInvalida):
        _entregar(r, reloj, 1)


def test_no_entregada_sin_motivo_no_cambia_nada() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    antes = list(r.eventos)
    with pytest.raises(TransicionInvalida, match="motivo"):
        r.cambiar(10, E.NO_ENTREGADA, O.REPARTIDOR, reloj())
    assert r.eventos == antes


def test_correccion_entregada_a_no_entregada_por_el_panel() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    r.cambiar(10, E.NO_ENTREGADA, O.PANEL, reloj(), usuario_id=3, motivo=MotivoNoEntrega.OTRO)
    assert r.estado(10) is E.NO_ENTREGADA
    assert r.estado(20) is E.LLEGANDO  # sigue siendo la próxima: k=1


def test_el_repartidor_no_puede_corregir_entregada_a_no_entregada() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    with pytest.raises(TransicionInvalida):
        r.cambiar(10, E.NO_ENTREGADA, O.REPARTIDOR, reloj(), motivo=MotivoNoEntrega.RECHAZO)


def test_el_historial_de_una_parada_cuenta_todo_en_orden() -> None:
    r, reloj = _ruta((1, 2))
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    r.cambiar(10, E.EN_CAMINO, O.PANEL, reloj(), usuario_id=5)
    pasos = [(e.estado_anterior, e.estado_nuevo) for e in r.historial(10)]
    assert pasos == [
        (None, E.PROGRAMADA),
        (E.PROGRAMADA, E.EN_CAMINO),
        (E.EN_CAMINO, E.LLEGANDO),
        (E.LLEGANDO, E.ENTREGADA),
        (E.ENTREGADA, E.EN_CAMINO),
        (E.EN_CAMINO, E.LLEGANDO),
    ]
    assert r.historial(10)[-1].origen is O.AUTOMATICO


def test_cada_evento_encadena_con_el_estado_anterior_del_siguiente() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    for orden in (2, 1, 4):
        _entregar(r, reloj, orden)
    for pid in r.paradas:
        historial = r.historial(pid)
        for previo, siguiente in pairwise(historial):
            assert siguiente.estado_anterior is previo.estado_nuevo


def test_hora_del_celular_valida_se_usa_en_el_evento_del_repartidor() -> None:
    r, reloj = _ruta((1, 2))
    r.salir(O.PANEL, reloj())
    celular = INICIO + timedelta(minutes=10)
    recibido = INICIO + timedelta(hours=1)
    (evento, *_) = r.cambiar(10, E.ENTREGADA, O.REPARTIDOR, recibido, ocurrido_en=celular)
    assert evento.hora == celular
    assert evento.ocurrido_en == celular
    assert evento.recibido_en == recibido


def test_hora_del_celular_en_el_futuro_usa_la_recepcion() -> None:
    r, reloj = _ruta((1, 2))
    r.salir(O.PANEL, reloj())
    recibido = INICIO + timedelta(hours=1)
    celular = recibido + timedelta(days=1)
    (evento, *_) = r.cambiar(10, E.ENTREGADA, O.REPARTIDOR, recibido, ocurrido_en=celular)
    assert evento.hora == recibido
    assert evento.ocurrido_en == celular


def test_los_eventos_automaticos_usan_la_hora_de_recepcion_del_disparador() -> None:
    r, reloj = _ruta((1, 2))
    r.salir(O.PANEL, reloj())
    recibido = INICIO + timedelta(hours=1)
    _, automatico = r.cambiar(
        10, E.ENTREGADA, O.REPARTIDOR, recibido, ocurrido_en=INICIO + timedelta(minutes=10)
    )
    assert automatico.origen is O.AUTOMATICO
    assert automatico.hora == recibido
    assert automatico.ocurrido_en is None


def test_reconstruir_desde_los_eventos_guardados_da_el_mismo_estado() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    _entregar(r, reloj, 3)

    copia = Recorrido.reconstruir(r.fecha_ruta, r.paradas, r.eventos, salio=True)

    assert _estados(copia) == _estados(r)
    assert copia.estado_ruta is r.estado_ruta


def test_reconstruir_permite_seguir_operando_igual_que_el_original() -> None:
    r, reloj = _ruta()
    r.salir(O.PANEL, reloj())
    _entregar(r, reloj, 1)
    copia = Recorrido.reconstruir(r.fecha_ruta, r.paradas, r.eventos, salio=True)

    momento = reloj()
    del_original = r.cambiar(10, E.EN_CAMINO, O.PANEL, momento)
    de_la_copia = copia.cambiar(10, E.EN_CAMINO, O.PANEL, momento)

    assert de_la_copia == del_original
    assert _estados(copia) == _estados(r)


def test_reconstruir_una_ruta_que_no_salio_no_tiene_llegando() -> None:
    r, _ = _ruta()
    copia = Recorrido.reconstruir(r.fecha_ruta, r.paradas, r.eventos, salio=False)
    assert copia.estado_ruta is EstadoRuta.PROGRAMADA
    assert _llegando(copia) == []


def test_reconstruir_rechaza_eventos_de_paradas_desconocidas() -> None:
    r, _ = _ruta((1,))
    with pytest.raises(ValueError, match="desconocida"):
        Recorrido.reconstruir(r.fecha_ruta, {}, r.eventos, salio=False)


# --- HU-07 / CU-12: cerrar la ruta en tanda ---------------------------------------------


def test_cerrar_el_resto_entrega_todas_las_abiertas_y_cierra_la_ruta() -> None:
    r, reloj = _ruta((1, 2, 3, 4, 5))
    r.salir(O.PANEL, reloj())
    assert r.cantidad_abiertas == 5

    eventos = r.cerrar_resto(O.PANEL, reloj(), usuario_id=7)

    assert [(e.parada_id, e.estado_anterior, e.estado_nuevo) for e in eventos] == [
        (10, E.LLEGANDO, E.ENTREGADA),
        (20, E.EN_CAMINO, E.ENTREGADA),
        (30, E.EN_CAMINO, E.ENTREGADA),
        (40, E.EN_CAMINO, E.ENTREGADA),
        (50, E.EN_CAMINO, E.ENTREGADA),
    ]
    assert {e.origen for e in eventos} == {O.PANEL}
    assert {e.usuario_id for e in eventos} == {7}
    assert set(_estados(r).values()) == {E.ENTREGADA}
    assert r.estado_ruta is EstadoRuta.CERRADA
    assert r.cantidad_abiertas == 0


def test_cerrar_el_resto_no_toca_las_ya_cerradas_ni_las_quitadas() -> None:
    r, reloj = _ruta((1, 2, 3, 4))
    r.salir(O.PANEL, reloj())
    r.cambiar(10, E.ENTREGADA, O.REPARTIDOR, reloj())
    r.cambiar(20, E.NO_ENTREGADA, O.REPARTIDOR, reloj(), motivo=MotivoNoEntrega.NO_HABIA_NADIE)

    eventos = r.cerrar_resto(O.PANEL, reloj())

    assert [e.parada_id for e in eventos] == [30, 40]
    assert _estados(r) == {1: E.ENTREGADA, 2: E.NO_ENTREGADA, 3: E.ENTREGADA, 4: E.ENTREGADA}
    assert r.estado_ruta is EstadoRuta.CERRADA


def test_cerrar_el_resto_sigue_el_orden_guardado_aunque_falte_el_1() -> None:
    # En las hojas reales el orden 1 puede no ser un pedido: la numeración tiene huecos.
    r, reloj = _ruta((4, 2, 7))
    r.salir(O.PANEL, reloj())

    eventos = r.cerrar_resto(O.PANEL, reloj())

    assert [r.paradas[e.parada_id] for e in eventos] == [2, 4, 7]
    assert r.estado_ruta is EstadoRuta.CERRADA


def test_cerrar_el_resto_deja_el_historial_valido_y_sin_llegando() -> None:
    r, reloj = _ruta((1, 2, 3))
    r.salir(O.PANEL, reloj())
    r.cerrar_resto(O.PANEL, reloj())
    assert _llegando(r) == []
    # Cada parada: PROGRAMADA -> EN_CAMINO -> (LLEGANDO ->) ENTREGADA, y nada más.
    assert [e.estado_nuevo for e in r.historial(10)] == [
        E.PROGRAMADA,
        E.EN_CAMINO,
        E.LLEGANDO,
        E.ENTREGADA,
    ]
    assert [e.estado_nuevo for e in r.historial(30)] == [E.PROGRAMADA, E.EN_CAMINO, E.ENTREGADA]


def test_cerrar_el_resto_sin_paradas_abiertas_se_rechaza_sin_cambiar_nada() -> None:
    r, reloj = _ruta((1, 2))
    r.salir(O.PANEL, reloj())
    r.cerrar_resto(O.PANEL, reloj())
    antes = list(r.eventos)
    with pytest.raises(NadaParaCerrar):
        r.cerrar_resto(O.PANEL, reloj())
    assert r.eventos == antes


def test_cerrar_el_resto_de_una_ruta_que_no_salio_se_rechaza() -> None:
    r, reloj = _ruta((1, 2))
    with pytest.raises(NadaParaCerrar):
        r.cerrar_resto(O.PANEL, reloj())
    assert r.estado_ruta is EstadoRuta.PROGRAMADA


def test_despues_de_cerrar_el_panel_puede_corregir_una_parada_y_reabre_la_ruta() -> None:
    r, reloj = _ruta((1, 2))
    r.salir(O.PANEL, reloj())
    r.cerrar_resto(O.PANEL, reloj())
    r.cambiar(20, E.EN_CAMINO, O.PANEL, reloj())  # CU-10: el panel corrige sin plazo
    assert r.estado_ruta is EstadoRuta.EN_CAMINO
    assert r.estado(20) is E.LLEGANDO  # RN-12 vuelve a elegir la próxima
