"""§10.3 y RN-20: eventos inmutables; el estado sale del último evento."""

from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.dominio.eventos import (
    DeshacerNoPermitido,
    Evento,
    crear_evento,
    estado_actual,
    hora_efectiva,
)
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.dominio.tiempo import ART

E = EstadoParada
FECHA = date(2026, 11, 24)
MEDIANOCHE_ART = datetime(2026, 11, 24, 3, 0, tzinfo=UTC)  # 00:00 ART
RECIBIDO = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)  # 12:00 ART


def _evento(anterior, nuevo, origen=OrigenEvento.PANEL, motivo=None, minuto=0) -> Evento:
    return Evento(
        parada_id=1,
        estado_anterior=anterior,
        estado_nuevo=nuevo,
        origen=origen,
        usuario_id=None,
        motivo=motivo,
        ocurrido_en=None,
        recibido_en=RECIBIDO + timedelta(minutes=minuto),
        hora=RECIBIDO + timedelta(minutes=minuto),
    )


def test_el_evento_es_inmutable() -> None:
    evento = _evento(None, E.PROGRAMADA, OrigenEvento.IMPORTACION)
    with pytest.raises(FrozenInstanceError):
        evento.estado_nuevo = E.ENTREGADA  # type: ignore[misc]


def test_estado_actual_sin_eventos_es_none() -> None:
    assert estado_actual([]) is None


def test_estado_actual_es_el_nuevo_del_ultimo_evento() -> None:
    eventos = [
        _evento(None, E.PROGRAMADA, OrigenEvento.IMPORTACION),
        _evento(E.PROGRAMADA, E.EN_CAMINO, minuto=1),
        _evento(E.EN_CAMINO, E.ENTREGADA, OrigenEvento.REPARTIDOR, minuto=2),
    ]
    assert estado_actual(eventos) is E.ENTREGADA


def test_una_correccion_es_un_evento_nuevo_y_no_borra_el_anterior() -> None:
    eventos = [
        _evento(None, E.PROGRAMADA, OrigenEvento.IMPORTACION),
        _evento(E.PROGRAMADA, E.EN_CAMINO),
        _evento(E.EN_CAMINO, E.ENTREGADA),
    ]
    corregido = [*eventos, _evento(E.ENTREGADA, E.EN_CAMINO)]
    assert estado_actual(corregido) is E.EN_CAMINO
    assert corregido[:3] == eventos


def test_crear_evento_toma_el_estado_anterior_del_historial() -> None:
    historial = [_evento(None, E.PROGRAMADA, OrigenEvento.IMPORTACION)]
    nuevo = crear_evento(
        historial,
        parada_id=1,
        hacia=E.EN_CAMINO,
        origen=OrigenEvento.PANEL,
        recibido_en=RECIBIDO,
        fecha_ruta=FECHA,
        usuario_id=7,
    )
    assert nuevo.estado_anterior is E.PROGRAMADA
    assert nuevo.estado_nuevo is E.EN_CAMINO
    assert nuevo.origen is OrigenEvento.PANEL
    assert nuevo.usuario_id == 7
    assert nuevo.recibido_en == RECIBIDO


def test_crear_evento_rechaza_transicion_invalida() -> None:
    historial = [_evento(None, E.PROGRAMADA, OrigenEvento.IMPORTACION)]
    with pytest.raises(TransicionInvalida):
        crear_evento(
            historial,
            parada_id=1,
            hacia=E.ENTREGADA,
            origen=OrigenEvento.PANEL,
            recibido_en=RECIBIDO,
            fecha_ruta=FECHA,
        )


def test_crear_evento_guarda_el_motivo() -> None:
    historial = [
        _evento(None, E.PROGRAMADA, OrigenEvento.IMPORTACION),
        _evento(E.PROGRAMADA, E.EN_CAMINO),
    ]
    nuevo = crear_evento(
        historial,
        parada_id=1,
        hacia=E.NO_ENTREGADA,
        origen=OrigenEvento.REPARTIDOR,
        recibido_en=RECIBIDO,
        fecha_ruta=FECHA,
        motivo=MotivoNoEntrega.NO_HABIA_NADIE,
    )
    assert nuevo.motivo is MotivoNoEntrega.NO_HABIA_NADIE


def test_crear_evento_sin_celular_usa_la_hora_de_recepcion() -> None:
    nuevo = crear_evento(
        [],
        parada_id=1,
        hacia=E.PROGRAMADA,
        origen=OrigenEvento.IMPORTACION,
        recibido_en=RECIBIDO,
        fecha_ruta=FECHA,
    )
    assert nuevo.ocurrido_en is None
    assert nuevo.hora == RECIBIDO


def test_crear_evento_guarda_las_dos_horas() -> None:
    celular = RECIBIDO - timedelta(minutes=5)
    nuevo = crear_evento(
        [_evento(None, E.PROGRAMADA, OrigenEvento.IMPORTACION), _evento(E.PROGRAMADA, E.EN_CAMINO)],
        parada_id=1,
        hacia=E.ENTREGADA,
        origen=OrigenEvento.REPARTIDOR,
        recibido_en=RECIBIDO,
        fecha_ruta=FECHA,
        ocurrido_en=celular,
    )
    assert nuevo.ocurrido_en == celular
    assert nuevo.recibido_en == RECIBIDO
    assert nuevo.hora == celular


# --- RN-20 ---------------------------------------------------------------


def test_rn20_hora_del_celular_dentro_de_la_ventana_se_usa() -> None:
    celular = datetime(2026, 11, 24, 11, 40, tzinfo=ART)
    assert hora_efectiva(celular, RECIBIDO, FECHA) == celular


def test_rn20_en_el_limite_inferior_exacto_se_usa() -> None:
    assert hora_efectiva(MEDIANOCHE_ART, RECIBIDO, FECHA) == MEDIANOCHE_ART


def test_rn20_en_el_limite_superior_exacto_se_usa() -> None:
    assert hora_efectiva(RECIBIDO, RECIBIDO, FECHA) == RECIBIDO


def test_rn20_un_segundo_antes_de_las_00_art_se_usa_la_recepcion() -> None:
    celular = MEDIANOCHE_ART - timedelta(seconds=1)
    assert hora_efectiva(celular, RECIBIDO, FECHA) == RECIBIDO


def test_rn20_celular_en_el_futuro_se_usa_la_recepcion() -> None:
    celular = RECIBIDO + timedelta(seconds=1)
    assert hora_efectiva(celular, RECIBIDO, FECHA) == RECIBIDO


def test_rn20_celular_del_dia_anterior_en_art_se_usa_la_recepcion() -> None:
    celular = datetime(2026, 11, 23, 23, 59, tzinfo=ART)
    assert hora_efectiva(celular, RECIBIDO, FECHA) == RECIBIDO


def test_rn20_la_medianoche_es_de_art_y_no_de_utc() -> None:
    # 01:00 UTC del 24 son las 22:00 ART del 23: antes de la ruta.
    celular = datetime(2026, 11, 24, 1, 0, tzinfo=UTC)
    assert hora_efectiva(celular, RECIBIDO, FECHA) == RECIBIDO


def test_rn20_sin_hora_del_celular_se_usa_la_recepcion() -> None:
    assert hora_efectiva(None, RECIBIDO, FECHA) == RECIBIDO


def test_rn20_exige_zona_horaria() -> None:
    with pytest.raises(ValueError, match="zona horaria"):
        hora_efectiva(datetime(2026, 11, 24, 10, 0), RECIBIDO, FECHA)
    with pytest.raises(ValueError, match="zona horaria"):
        hora_efectiva(None, datetime(2026, 11, 24, 10, 0), FECHA)


def test_rn20_el_resultado_siempre_es_utc() -> None:
    celular = datetime(2026, 11, 24, 11, 40, tzinfo=ART)
    assert hora_efectiva(celular, RECIBIDO, FECHA).tzinfo is UTC


# --- CU-15: deshacer del repartidor (ventana de 2 minutos, hora del celular) ----------------

CIERRE = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)


def _cierre(origen=OrigenEvento.REPARTIDOR) -> Evento:
    return Evento(
        parada_id=1,
        estado_anterior=E.LLEGANDO,
        estado_nuevo=E.ENTREGADA,
        origen=origen,
        usuario_id=None,
        motivo=None,
        ocurrido_en=CIERRE,
        recibido_en=CIERRE,
        hora=CIERRE,
    )


def _deshacer(segundos: int, historial=None, origen=OrigenEvento.REPARTIDOR) -> Evento:
    hora = CIERRE + timedelta(seconds=segundos)
    return crear_evento(
        historial or [_cierre()],
        parada_id=1,
        hacia=E.EN_CAMINO,
        origen=origen,
        recibido_en=hora + timedelta(minutes=30),  # llegó tarde por falta de señal
        fecha_ruta=FECHA,
        ocurrido_en=hora,
    )


@pytest.mark.parametrize("segundos", [0, 119, 120, 150])
def test_deshacer_dentro_de_la_ventana_se_acepta(segundos: int) -> None:
    assert _deshacer(segundos).estado_nuevo is E.EN_CAMINO


def test_deshacer_pasada_la_ventana_se_rechaza() -> None:
    with pytest.raises(DeshacerNoPermitido, match="2 minutos"):
        _deshacer(151)


def test_la_ventana_usa_la_hora_del_celular_no_la_de_recepcion() -> None:
    # Llegó 30 minutos después al servidor, pero en el celular pasaron 10 segundos.
    assert _deshacer(10).hora == CIERRE + timedelta(seconds=10)


def test_el_repartidor_no_deshace_lo_que_corrigio_el_panel() -> None:
    with pytest.raises(DeshacerNoPermitido, match="panel"):
        _deshacer(5, [_cierre(OrigenEvento.PANEL)])


def test_el_panel_deshace_sin_ventana() -> None:
    evento = _deshacer(3600, origen=OrigenEvento.PANEL)
    assert evento.estado_nuevo is E.EN_CAMINO


def test_el_id_de_accion_queda_en_el_evento() -> None:
    clave = uuid4()
    evento = crear_evento(
        [_evento(None, E.PROGRAMADA, OrigenEvento.IMPORTACION), _evento(E.PROGRAMADA, E.EN_CAMINO)],
        parada_id=1,
        hacia=E.ENTREGADA,
        origen=OrigenEvento.REPARTIDOR,
        recibido_en=RECIBIDO,
        fecha_ruta=FECHA,
        id_accion=clave,
    )
    assert evento.id_accion == clave
