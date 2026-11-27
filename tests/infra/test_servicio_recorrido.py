"""El estado de la parada y sus eventos se guardan juntos, en una sola transacción (§10.3)."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from itertools import count
from uuid import uuid4

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import (
    Cobro,
    EstadoParada,
    EstadoRuta,
    FormaPago,
    MotivoNoEntrega,
    OrigenEvento,
)
from seguimiento.dominio.eventos import DeshacerNoPermitido
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.dominio.recorrido import NadaParaCerrar
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta
from seguimiento.infra.servicio_recorrido import (
    ClaveDeAccionUsada,
    alta_parada,
    cambiar_estado,
    cerrar_ruta_en_tanda,
    salir_ruta,
)

pytestmark = pytest.mark.integracion

E = EstadoParada
O = OrigenEvento  # noqa: E741
INICIO = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
_NUMEROS = count(1)  # comprobantes ficticios únicos


@pytest.fixture
def sesion(engine: Engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s


def _momento(minutos: int) -> datetime:
    return INICIO + timedelta(minutes=minutos)


def _armar_ruta(
    sesion: Session, cantidad: int = 3, repartidor: str = "Repartidor Uno"
) -> tuple[int, list[int]]:
    ruta = Ruta(fecha=date(2026, 11, 24), repartidor=repartidor)
    sesion.add(ruta)
    sesion.flush()
    ids = []
    for orden in range(1, cantidad + 1):
        pedido = Pedido(comprobante=f"FA9999-{next(_NUMEROS):08d}", nombre="Cliente Ficticio")
        sesion.add(pedido)
        sesion.flush()
        parada = alta_parada(sesion, ruta.id, pedido.id, orden, _momento(orden))
        ids.append(parada.id)
    sesion.commit()
    return ruta.id, ids


def _estados(sesion: Session, ids: list[int]) -> list[EstadoParada]:
    sesion.expire_all()
    return [sesion.get(Parada, pid).estado for pid in ids]


def _contar_eventos(sesion: Session) -> int:
    return sesion.scalar(select(func.count()).select_from(Evento)) or 0


def _verificar_invariantes(sesion: Session, ruta_id: int) -> None:
    """parada.estado es copia del último evento; nunca hay dos LLEGANDO en la ruta."""
    sesion.expire_all()
    paradas = sesion.scalars(select(Parada).where(Parada.ruta_id == ruta_id)).all()
    for parada in paradas:
        ultimo = sesion.scalars(
            select(Evento).where(Evento.parada_id == parada.id).order_by(Evento.id.desc())
        ).first()
        assert ultimo is not None
        assert parada.estado is ultimo.estado_nuevo
    assert sum(p.estado is E.LLEGANDO for p in paradas) <= 1


def test_alta_guarda_la_parada_programada_y_su_primer_evento(sesion: Session) -> None:
    ruta_id, (parada_id,) = _armar_ruta(sesion, 1)
    parada = sesion.get(Parada, parada_id)
    assert parada.estado is E.PROGRAMADA
    (evento,) = sesion.scalars(select(Evento).where(Evento.parada_id == parada_id)).all()
    assert (evento.estado_anterior, evento.estado_nuevo, evento.origen) == (
        None,
        E.PROGRAMADA,
        O.IMPORTACION,
    )
    assert sesion.get(Ruta, ruta_id).estado is EstadoRuta.PROGRAMADA
    _verificar_invariantes(sesion, ruta_id)


def test_salida_deja_la_primera_llegando_y_las_demas_en_camino(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    sesion.commit()
    assert _estados(sesion, ids) == [E.LLEGANDO, E.EN_CAMINO, E.EN_CAMINO]
    assert sesion.get(Ruta, ruta_id).estado is EstadoRuta.EN_CAMINO
    _verificar_invariantes(sesion, ruta_id)


def test_entregar_guarda_el_evento_y_pasa_la_siguiente_a_llegando(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    sesion.commit()

    nuevos = cambiar_estado(
        sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20), usuario_id=None
    )
    sesion.commit()

    assert [(e.parada_id, e.estado_nuevo, e.origen) for e in nuevos] == [
        (ids[0], E.ENTREGADA, O.REPARTIDOR),
        (ids[1], E.LLEGANDO, O.AUTOMATICO),
    ]
    assert _estados(sesion, ids) == [E.ENTREGADA, E.LLEGANDO, E.EN_CAMINO]
    _verificar_invariantes(sesion, ruta_id)


def test_deshacer_actualiza_las_dos_paradas_y_deja_historial(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    cambiar_estado(sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20))
    sesion.commit()
    antes = _contar_eventos(sesion)

    cambiar_estado(sesion, ids[0], E.EN_CAMINO, O.REPARTIDOR, _momento(21))
    sesion.commit()

    assert _estados(sesion, ids) == [E.LLEGANDO, E.EN_CAMINO, E.EN_CAMINO]
    assert _contar_eventos(sesion) == antes + 3  # deshacer + baja de la 2 + alta de la 1
    _verificar_invariantes(sesion, ruta_id)


def test_cerrar_la_ultima_cierra_la_ruta_y_deshacer_la_reabre(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion, 2)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    for minuto, pid in enumerate(ids, start=20):
        cambiar_estado(sesion, pid, E.ENTREGADA, O.REPARTIDOR, _momento(minuto))
    sesion.commit()
    assert sesion.get(Ruta, ruta_id).estado is EstadoRuta.CERRADA
    assert _estados(sesion, ids) == [E.ENTREGADA, E.ENTREGADA]

    cambiar_estado(sesion, ids[1], E.EN_CAMINO, O.PANEL, _momento(30), usuario_id=None)
    sesion.commit()

    assert sesion.get(Ruta, ruta_id).estado is EstadoRuta.EN_CAMINO
    assert _estados(sesion, ids) == [E.ENTREGADA, E.LLEGANDO]
    _verificar_invariantes(sesion, ruta_id)


def test_no_entregada_guarda_el_motivo_y_las_dos_horas(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion, 2)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    celular = _momento(18)
    cambiar_estado(
        sesion,
        ids[0],
        E.NO_ENTREGADA,
        O.REPARTIDOR,
        _momento(25),
        motivo=MotivoNoEntrega.NO_HABIA_NADIE,
        ocurrido_en=celular,
    )
    sesion.commit()
    evento = sesion.scalars(
        select(Evento).where(Evento.parada_id == ids[0], Evento.estado_nuevo == E.NO_ENTREGADA)
    ).one()
    assert evento.motivo is MotivoNoEntrega.NO_HABIA_NADIE
    assert evento.ocurrido_en == celular
    assert evento.recibido_en == _momento(25)
    _verificar_invariantes(sesion, ruta_id)


def test_transicion_invalida_no_escribe_nada(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    sesion.commit()
    antes = _contar_eventos(sesion)

    with pytest.raises(TransicionInvalida):
        cambiar_estado(sesion, ids[1], E.LLEGANDO, O.PANEL, _momento(11))
    sesion.rollback()

    assert _contar_eventos(sesion) == antes
    assert _estados(sesion, ids) == [E.LLEGANDO, E.EN_CAMINO, E.EN_CAMINO]


def test_eventos_y_estado_se_guardan_en_la_misma_transaccion(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    sesion.commit()
    antes = _contar_eventos(sesion)

    cambiar_estado(sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20))
    sesion.rollback()  # el que llamó no confirmó: no queda ni el evento ni el estado nuevo

    assert _contar_eventos(sesion) == antes
    assert _estados(sesion, ids) == [E.LLEGANDO, E.EN_CAMINO, E.EN_CAMINO]
    _verificar_invariantes(sesion, ruta_id)


def test_cada_operacion_reconstruye_desde_la_base_con_sesiones_distintas(
    engine: Engine,
) -> None:
    with Session(engine) as s:
        ruta_id, ids = _armar_ruta(s)
    with Session(engine) as s:
        salir_ruta(s, ruta_id, O.PANEL, _momento(10))
        s.commit()
    with Session(engine) as s:
        cambiar_estado(s, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20))
        s.commit()
    with Session(engine) as s:
        cambiar_estado(s, ids[0], E.EN_CAMINO, O.REPARTIDOR, _momento(21))
        s.commit()
    with Session(engine) as s:
        assert _estados(s, ids) == [E.LLEGANDO, E.EN_CAMINO, E.EN_CAMINO]
        _verificar_invariantes(s, ruta_id)


def test_los_eventos_se_guardan_en_el_orden_en_que_ocurrieron(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion, 2)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    cambiar_estado(sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20))
    sesion.commit()
    eventos = sesion.scalars(select(Evento).order_by(Evento.id)).all()
    ultimos = [(e.parada_id, e.estado_nuevo) for e in eventos[-2:]]
    assert ultimos == [(ids[0], E.ENTREGADA), (ids[1], E.LLEGANDO)]


def test_parada_inexistente_se_informa(sesion: Session) -> None:
    _armar_ruta(sesion, 1)
    with pytest.raises(LookupError, match="parada"):
        cambiar_estado(sesion, 999999, E.ENTREGADA, O.PANEL, _momento(5))


def test_ruta_inexistente_se_informa(sesion: Session) -> None:
    with pytest.raises(LookupError, match="ruta"):
        salir_ruta(sesion, 999999, O.PANEL, _momento(5))


# --- TT-10: idempotencia (CU-17) y deshacer del repartidor (CU-15) ---------------------------


def _en_camino(
    sesion: Session, cantidad: int = 3, repartidor: str = "Repartidor Uno"
) -> tuple[int, list[int]]:
    ruta_id, ids = _armar_ruta(sesion, cantidad, repartidor)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    sesion.commit()
    return ruta_id, ids


def test_una_accion_repetida_no_duplica_eventos(sesion: Session) -> None:
    ruta_id, ids = _en_camino(sesion)
    clave = uuid4()
    primera = cambiar_estado(
        sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20), id_accion=clave
    )
    sesion.commit()
    antes = _contar_eventos(sesion)
    repetida = cambiar_estado(
        sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(21), id_accion=clave
    )
    sesion.commit()
    assert len(primera) >= 1
    assert repetida == []
    assert _contar_eventos(sesion) == antes
    _verificar_invariantes(sesion, ruta_id)


def test_dos_claves_distintas_son_dos_acciones(sesion: Session) -> None:
    _ruta_id, ids = _en_camino(sesion)
    cambiar_estado(sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20), id_accion=uuid4())
    with pytest.raises(TransicionInvalida):
        cambiar_estado(sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(21), id_accion=uuid4())


def test_una_clave_usada_en_otra_parada_es_un_conflicto_y_no_escribe(sesion: Session) -> None:
    ruta_id, ids = _en_camino(sesion)
    clave = uuid4()
    cambiar_estado(sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20), id_accion=clave)
    sesion.commit()
    antes = _contar_eventos(sesion)
    with pytest.raises(ClaveDeAccionUsada):
        cambiar_estado(sesion, ids[1], E.ENTREGADA, O.REPARTIDOR, _momento(21), id_accion=clave)
    sesion.rollback()
    assert _contar_eventos(sesion) == antes
    assert issubclass(ClaveDeAccionUsada, TransicionInvalida)  # el celular la descarta (409)
    _verificar_invariantes(sesion, ruta_id)


def test_una_clave_usada_en_otra_ruta_tambien_es_un_conflicto(sesion: Session) -> None:
    _ruta_id, ids = _en_camino(sesion)
    _otra_ruta, otros = _en_camino(sesion, repartidor="Repartidor Dos")
    clave = uuid4()
    cambiar_estado(sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20), id_accion=clave)
    sesion.commit()
    with pytest.raises(ClaveDeAccionUsada):
        cambiar_estado(sesion, otros[0], E.ENTREGADA, O.REPARTIDOR, _momento(21), id_accion=clave)
    sesion.rollback()


def test_la_base_rechaza_dos_eventos_con_la_misma_clave(sesion: Session) -> None:
    _ruta_id, ids = _en_camino(sesion)
    clave = uuid4()
    cambiar_estado(sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20), id_accion=clave)
    sesion.commit()
    sesion.add(
        Evento(
            parada_id=ids[1],
            estado_anterior=E.EN_CAMINO,
            estado_nuevo=E.ENTREGADA,
            origen=O.REPARTIDOR,
            id_accion=clave,
            recibido_en=_momento(30),
        )
    )
    with pytest.raises(IntegrityError):
        sesion.flush()
    sesion.rollback()


def test_el_repartidor_deshace_dentro_de_los_2_minutos(sesion: Session) -> None:
    ruta_id, ids = _en_camino(sesion)
    cambiar_estado(
        sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20), ocurrido_en=_momento(20)
    )
    cambiar_estado(
        sesion, ids[0], E.EN_CAMINO, O.REPARTIDOR, _momento(21), ocurrido_en=_momento(21)
    )
    sesion.commit()
    assert _estados(sesion, ids) == [E.LLEGANDO, E.EN_CAMINO, E.EN_CAMINO]
    _verificar_invariantes(sesion, ruta_id)


def test_el_deshacer_fuera_de_ventana_no_escribe_nada(sesion: Session) -> None:
    ruta_id, ids = _en_camino(sesion)
    cambiar_estado(
        sesion, ids[0], E.ENTREGADA, O.REPARTIDOR, _momento(20), ocurrido_en=_momento(20)
    )
    sesion.commit()
    antes = _contar_eventos(sesion)
    with pytest.raises(DeshacerNoPermitido):
        cambiar_estado(
            sesion, ids[0], E.EN_CAMINO, O.REPARTIDOR, _momento(30), ocurrido_en=_momento(30)
        )
    sesion.rollback()
    assert _contar_eventos(sesion) == antes
    _verificar_invariantes(sesion, ruta_id)


# --- HU-07 / CU-12: cerrar la ruta en tanda -----------------------------------------------


def test_cerrar_ruta_entrega_las_abiertas_y_cierra_la_ruta(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion, 5)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    sesion.commit()

    eventos = cerrar_ruta_en_tanda(sesion, ruta_id, O.PANEL, _momento(20), usuario_id=None)
    sesion.commit()

    assert len(eventos) == 5
    assert {e.origen for e in eventos} == {O.PANEL}
    assert _estados(sesion, ids) == [E.ENTREGADA] * 5
    assert sesion.get(Ruta, ruta_id).estado is EstadoRuta.CERRADA
    _verificar_invariantes(sesion, ruta_id)


def test_cerrar_ruta_deja_el_cobro_en_efectivo_sin_dato(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion, 2)
    efectivo = sesion.get(Parada, ids[0])
    efectivo.forma_pago = FormaPago.EFECTIVO
    efectivo.cobro = Cobro.SIN_DATO
    transferencia = sesion.get(Parada, ids[1])
    transferencia.forma_pago = FormaPago.TRANSFERENCIA
    transferencia.cobro = Cobro.NO_APLICA
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    sesion.commit()

    cerrar_ruta_en_tanda(sesion, ruta_id, O.PANEL, _momento(20))
    sesion.commit()

    sesion.expire_all()
    assert sesion.get(Parada, ids[0]).cobro is Cobro.SIN_DATO
    assert sesion.get(Parada, ids[1]).cobro is Cobro.NO_APLICA


def test_cerrar_ruta_respeta_lo_que_ya_cerro_el_repartidor(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion, 3)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    cambiar_estado(
        sesion, ids[0], E.NO_ENTREGADA, O.REPARTIDOR, _momento(11), motivo=MotivoNoEntrega.OTRO
    )
    sesion.commit()

    eventos = cerrar_ruta_en_tanda(sesion, ruta_id, O.PANEL, _momento(20))
    sesion.commit()

    assert len(eventos) == 2
    assert _estados(sesion, ids) == [E.NO_ENTREGADA, E.ENTREGADA, E.ENTREGADA]


def test_cerrar_ruta_sin_abiertas_no_escribe_nada(sesion: Session) -> None:
    ruta_id, ids = _armar_ruta(sesion, 2)
    antes = _contar_eventos(sesion)
    with pytest.raises(NadaParaCerrar):  # todavía no salió
        cerrar_ruta_en_tanda(sesion, ruta_id, O.PANEL, _momento(20))
    sesion.rollback()
    assert _contar_eventos(sesion) == antes
    assert _estados(sesion, ids) == [E.PROGRAMADA] * 2


def test_cerrar_ruta_dos_veces_no_duplica_eventos(sesion: Session) -> None:
    ruta_id, _ = _armar_ruta(sesion, 2)
    salir_ruta(sesion, ruta_id, O.PANEL, _momento(10))
    cerrar_ruta_en_tanda(sesion, ruta_id, O.PANEL, _momento(20))
    sesion.commit()
    antes = _contar_eventos(sesion)
    with pytest.raises(NadaParaCerrar):
        cerrar_ruta_en_tanda(sesion, ruta_id, O.PANEL, _momento(21))
    sesion.rollback()
    assert _contar_eventos(sesion) == antes


def test_cerrar_ruta_inexistente_se_informa(sesion: Session) -> None:
    with pytest.raises(LookupError):
        cerrar_ruta_en_tanda(sesion, 999, O.PANEL, _momento(1))
