"""HU-11: deshacer la última acción del repartidor, guardado en una sola transacción (CU-15)."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import (
    Cobro,
    EstadoRuta,
    FormaPago,
    MotivoNoEntrega,
)
from seguimiento.dominio.eventos import DeshacerNoPermitido
from seguimiento.infra.modelos import Parada, Ruta
from seguimiento.infra.servicio_recorrido import (
    ClaveDeAccionUsada,
    cambiar_estado,
    deshacer_accion,
)
from tests.infra.test_servicio_recorrido import (
    E,
    O,
    _contar_eventos,
    _en_camino,
    _estados,
    _momento,
    _verificar_invariantes,
)
from tests.infra.test_servicio_recorrido import sesion as sesion

pytestmark = pytest.mark.integracion


def _marcar(sesion: Session, parada_id: int, minuto: int, **extra) -> UUID:
    clave = uuid4()
    hacia = extra.pop("hacia", E.ENTREGADA)
    cambiar_estado(
        sesion,
        parada_id,
        hacia,
        O.REPARTIDOR,
        _momento(minuto),
        ocurrido_en=_momento(minuto),
        id_accion=clave,
        **extra,
    )
    sesion.commit()
    return clave


def _deshacer(sesion: Session, parada_id: int, deshace: UUID, minuto: int, **extra):
    eventos = deshacer_accion(
        sesion,
        parada_id,
        _momento(minuto),
        deshace=deshace,
        id_accion=extra.pop("id_accion", uuid4()),
        ocurrido_en=_momento(minuto),
        **extra,
    )
    sesion.commit()
    return eventos


def test_deshacer_vuelve_a_en_camino_y_recalcula_llegando(sesion: Session) -> None:
    ruta_id, ids = _en_camino(sesion)
    clave = _marcar(sesion, ids[0], 20)
    assert _estados(sesion, ids) == [E.ENTREGADA, E.LLEGANDO, E.EN_CAMINO]

    eventos = _deshacer(sesion, ids[0], clave, 21)

    assert eventos
    assert _estados(sesion, ids) == [E.LLEGANDO, E.EN_CAMINO, E.EN_CAMINO]
    _verificar_invariantes(sesion, ruta_id)


@pytest.mark.parametrize("cobrado", [True, False])
def test_deshacer_un_efectivo_deja_el_cobro_sin_dato(sesion: Session, cobrado: bool) -> None:
    _ruta_id, ids = _en_camino(sesion)
    parada = sesion.get_one(Parada, ids[0])
    parada.forma_pago, parada.cobro = FormaPago.EFECTIVO, Cobro.SIN_DATO
    sesion.commit()
    clave = _marcar(sesion, ids[0], 20, cobrado=cobrado)
    sesion.expire_all()
    assert sesion.get_one(Parada, ids[0]).cobro is (Cobro.SI if cobrado else Cobro.NO)

    _deshacer(sesion, ids[0], clave, 21)

    sesion.expire_all()
    assert sesion.get_one(Parada, ids[0]).cobro is Cobro.SIN_DATO


def test_deshacer_sin_efectivo_no_toca_el_cobro(sesion: Session) -> None:
    _ruta_id, ids = _en_camino(sesion)
    parada = sesion.get_one(Parada, ids[0])
    parada.forma_pago, parada.cobro = FormaPago.TRANSFERENCIA, Cobro.NO_APLICA
    sesion.commit()
    clave = _marcar(sesion, ids[0], 20)
    _deshacer(sesion, ids[0], clave, 21)
    sesion.expire_all()
    assert sesion.get_one(Parada, ids[0]).cobro is Cobro.NO_APLICA


def test_deshacer_un_no_entregado_borra_la_nota(sesion: Session) -> None:
    _ruta_id, ids = _en_camino(sesion)
    clave = _marcar(
        sesion,
        ids[0],
        20,
        hacia=E.NO_ENTREGADA,
        motivo=MotivoNoEntrega.OTRO,
        nota_no_entrega="Nota ficticia",
    )
    _deshacer(sesion, ids[0], clave, 21)
    sesion.expire_all()
    parada = sesion.get_one(Parada, ids[0])
    assert (parada.estado, parada.nota_no_entrega) == (E.LLEGANDO, None)


def test_deshacer_la_ultima_reabre_la_ruta(sesion: Session) -> None:
    ruta_id, ids = _en_camino(sesion, cantidad=1)
    clave = _marcar(sesion, ids[0], 20)
    assert sesion.get_one(Ruta, ruta_id).estado is EstadoRuta.CERRADA
    _deshacer(sesion, ids[0], clave, 21)
    sesion.expire_all()
    assert sesion.get_one(Ruta, ruta_id).estado is EstadoRuta.EN_CAMINO
    _verificar_invariantes(sesion, ruta_id)


def test_el_mismo_deshacer_reenviado_no_escribe_dos_veces(sesion: Session) -> None:
    ruta_id, ids = _en_camino(sesion)
    clave = _marcar(sesion, ids[0], 20)
    del_deshacer = uuid4()
    _deshacer(sesion, ids[0], clave, 21, id_accion=del_deshacer)
    antes = _contar_eventos(sesion)

    assert _deshacer(sesion, ids[0], clave, 22, id_accion=del_deshacer) == []
    assert _contar_eventos(sesion) == antes
    _verificar_invariantes(sesion, ruta_id)


def test_la_clave_del_deshacer_usada_en_otra_parada_es_un_conflicto(sesion: Session) -> None:
    _ruta_id, ids = _en_camino(sesion)
    otra = _marcar(sesion, ids[1], 19)
    clave = _marcar(sesion, ids[0], 20)
    with pytest.raises(ClaveDeAccionUsada):
        _deshacer(sesion, ids[0], clave, 21, id_accion=otra)
    sesion.rollback()


def test_fuera_de_los_2_minutos_no_escribe_nada(sesion: Session) -> None:
    _ruta_id, ids = _en_camino(sesion)
    clave = _marcar(sesion, ids[0], 20)
    antes = _contar_eventos(sesion)
    with pytest.raises(DeshacerNoPermitido, match="2 minutos"):
        _deshacer(sesion, ids[0], clave, 23)
    sesion.rollback()
    assert _contar_eventos(sesion) == antes
    assert _estados(sesion, ids) == [E.ENTREGADA, E.LLEGANDO, E.EN_CAMINO]


def test_si_la_oficina_corrigio_no_se_pisa_ni_el_cobro(sesion: Session) -> None:
    _ruta_id, ids = _en_camino(sesion)
    parada = sesion.get_one(Parada, ids[0])
    parada.forma_pago, parada.cobro = FormaPago.EFECTIVO, Cobro.SIN_DATO
    sesion.commit()
    clave = _marcar(sesion, ids[0], 20, cobrado=True)
    cambiar_estado(
        sesion, ids[0], E.NO_ENTREGADA, O.PANEL, _momento(21), motivo=MotivoNoEntrega.RECHAZO
    )
    sesion.commit()
    with pytest.raises(DeshacerNoPermitido, match="oficina"):
        _deshacer(sesion, ids[0], clave, 21)
    sesion.rollback()
    sesion.expire_all()
    parada = sesion.get_one(Parada, ids[0])
    assert (parada.estado, parada.cobro) == (E.NO_ENTREGADA, Cobro.SI)


def test_una_parada_de_otra_ruta_no_existe_para_ese_link(sesion: Session) -> None:
    _ruta_id, ids = _en_camino(sesion)
    otra_ruta, _ = _en_camino(sesion, repartidor="Repartidor Dos")
    clave = _marcar(sesion, ids[0], 20)
    with pytest.raises(LookupError):
        _deshacer(sesion, ids[0], clave, 21, ruta_autorizada=otra_ruta)
    sesion.rollback()
