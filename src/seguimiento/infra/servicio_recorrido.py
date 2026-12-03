"""Guarda en la base lo que decide el motor de estados (`dominio.recorrido`).

Cada función trabaja dentro de la transacción de la sesión que recibe y NO confirma: en esa
única transacción se insertan los Eventos nuevos, se actualiza `parada.estado` (copia del
estado del último evento, §10.3) y `ruta.estado`. Quien llama hace `commit()` o `rollback()`,
y con cualquiera de los dos queda todo o no queda nada.

La ruta se lee con `SELECT ... FOR UPDATE`: dos cambios simultáneos sobre la misma ruta se
ejecutan uno después del otro y RN-12 siempre se calcula sobre el estado real.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import (
    Cobro,
    EstadoParada,
    EstadoRuta,
    FormaPago,
    MotivoNoEntrega,
    OrigenEvento,
)
from seguimiento.dominio.eventos import DeshacerEnConflicto, hora_efectiva
from seguimiento.dominio.eventos import Evento as EventoDominio
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.dominio.recorrido import Recorrido
from seguimiento.infra.modelos import Evento, Parada, Ruta
from seguimiento.infra.servicio_alertas import CONFLICTO, REVISION, TIPO_ALERTA, conflicto_previo


class CobroInvalido(ValueError):
    """El dato de cobro no se corresponde con la forma de pago (RN-13)."""


class ClaveDeAccionUsada(TransicionInvalida):
    """El `id_accion` ya se usó en otra parada: no es un reenvío, es un conflicto (CU-17 FA-1)."""


def _ya_aplicada(sesion: Session, parada_id: int, id_accion: UUID | None) -> bool:
    """CU-17: True si esa acción ya se registró en esta parada (un reenvío).

    La clave es única en toda la base: si ya se usó en otra parada, de esta ruta o de otra,
    lanza `ClaveDeAccionUsada`.
    """
    if id_accion is None:
        return False
    usada_en = sesion.scalars(select(Evento.parada_id).where(Evento.id_accion == id_accion)).first()
    if usada_en is not None and usada_en != parada_id:
        raise ClaveDeAccionUsada("Esa acción ya se registró en otra parada")
    return usada_en == parada_id


def _parada_autorizada(sesion: Session, parada_id: int, ruta_autorizada: int | None) -> Parada:
    parada = sesion.get(Parada, parada_id)
    if parada is None or (ruta_autorizada is not None and parada.ruta_id != ruta_autorizada):
        raise LookupError(f"No existe la parada {parada_id}")
    return parada


def _a_dominio(evento: Evento, ruta: Ruta) -> EventoDominio:
    return EventoDominio(
        parada_id=evento.parada_id,
        estado_anterior=evento.estado_anterior,
        estado_nuevo=evento.estado_nuevo,
        origen=evento.origen,
        usuario_id=evento.usuario_id,
        motivo=evento.motivo,
        ocurrido_en=evento.ocurrido_en,
        recibido_en=evento.recibido_en,
        hora=hora_efectiva(evento.ocurrido_en, evento.recibido_en, ruta.fecha),
        id_accion=evento.id_accion,
    )


def _cargar(sesion: Session, ruta_id: int) -> tuple[Ruta, Recorrido]:
    ruta = sesion.scalars(
        select(Ruta)
        .where(Ruta.id == ruta_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if ruta is None:
        raise LookupError(f"No existe la ruta {ruta_id}")
    paradas = dict(
        sesion.execute(select(Parada.id, Parada.orden).where(Parada.ruta_id == ruta_id)).all()
    )
    eventos = sesion.scalars(
        select(Evento).where(Evento.parada_id.in_(paradas)).order_by(Evento.id)
    ).all()
    recorrido = Recorrido.reconstruir(
        ruta.fecha,
        paradas,
        [
            _a_dominio(e, ruta)
            for e in eventos
            if e.datos.get(TIPO_ALERTA) not in (CONFLICTO, REVISION)
        ],
        salio=ruta.estado is not EstadoRuta.PROGRAMADA,
    )
    return ruta, recorrido


def _guardar(
    sesion: Session, ruta: Ruta, recorrido: Recorrido, nuevos: list[EventoDominio]
) -> list[Evento]:
    guardados = [
        Evento(
            parada_id=e.parada_id,
            estado_anterior=e.estado_anterior,
            estado_nuevo=e.estado_nuevo,
            origen=e.origen,
            usuario_id=e.usuario_id,
            motivo=e.motivo,
            ocurrido_en=e.ocurrido_en,
            recibido_en=e.recibido_en,
            id_accion=e.id_accion,
        )
        for e in nuevos
    ]
    # Se insertan de a uno para que los id respeten el orden en que ocurrieron.
    for evento in guardados:
        sesion.add(evento)
        sesion.flush()
    for parada_id in {e.parada_id for e in nuevos}:
        parada = sesion.get(Parada, parada_id)
        assert parada is not None
        parada.estado = recorrido.estado(parada_id)  # type: ignore[assignment]
    ruta.estado = recorrido.estado_ruta
    sesion.flush()
    return guardados


def alta_parada(
    sesion: Session,
    ruta_id: int,
    pedido_id: int,
    orden: int,
    recibido_en: datetime,
    **datos: Any,
) -> Parada:
    """Crea la parada (PROGRAMADA) y su primer evento, que viene de la importación."""
    ruta, recorrido = _cargar(sesion, ruta_id)
    parada = Parada(ruta_id=ruta_id, pedido_id=pedido_id, orden=orden, **datos)
    sesion.add(parada)
    sesion.flush()
    evento = recorrido.alta(parada.id, orden, recibido_en)
    _guardar(sesion, ruta, recorrido, [evento])
    return parada


def salir_ruta(
    sesion: Session,
    ruta_id: int,
    origen: OrigenEvento,
    recibido_en: datetime,
    *,
    usuario_id: int | None = None,
) -> list[Evento]:
    """CU-05: la ruta sale; las paradas pasan a EN_CAMINO y la primera a LLEGANDO."""
    ruta, recorrido = _cargar(sesion, ruta_id)
    nuevos = recorrido.salir(origen, recibido_en, usuario_id=usuario_id)
    return _guardar(sesion, ruta, recorrido, nuevos)


def cerrar_ruta_en_tanda(
    sesion: Session,
    ruta_id: int,
    origen: OrigenEvento,
    recibido_en: datetime,
    *,
    usuario_id: int | None = None,
) -> list[Evento]:
    """CU-12: todas las paradas abiertas pasan a ENTREGADA y la ruta queda CERRADA.

    No toca `parada.cobro`: en efectivo ya está en SIN_DATO desde la importación y el cobro
    solo lo carga el repartidor o se edita a mano (RN-13). Lanza `NadaParaCerrar` si no queda
    ninguna abierta (por ejemplo, un segundo clic), sin escribir nada.
    """
    ruta, recorrido = _cargar(sesion, ruta_id)
    nuevos = recorrido.cerrar_resto(origen, recibido_en, usuario_id=usuario_id)
    return _guardar(sesion, ruta, recorrido, nuevos)


def cambiar_estado(
    sesion: Session,
    parada_id: int,
    hacia: EstadoParada,
    origen: OrigenEvento,
    recibido_en: datetime,
    *,
    ruta_autorizada: int | None = None,
    cobrado: bool | None = None,
    usuario_id: int | None = None,
    motivo: MotivoNoEntrega | None = None,
    nota_no_entrega: str | None = None,
    estado_esperado: EstadoParada | None = None,
    ocurrido_en: datetime | None = None,
    id_accion: UUID | None = None,
) -> list[Evento]:
    """Entregar, no entregar, "Voy a esta", quitar...: el cambio pedido más lo que dispara RN-12.

    Con `id_accion` es idempotente (CU-17): si esa acción ya se aplicó a esta parada devuelve
    una lista vacía y no escribe nada; un cambio real siempre devuelve al menos un evento. Si
    la clave ya se usó en otra parada (de esta ruta o de otra) lanza `ClaveDeAccionUsada`.
    """
    parada = _parada_autorizada(sesion, parada_id, ruta_autorizada)
    ruta, recorrido = _cargar(sesion, parada.ruta_id)
    if _ya_aplicada(sesion, parada_id, id_accion):
        return []
    if estado_esperado is not None and recorrido.estado(parada_id) is not estado_esperado:
        raise TransicionInvalida("La parada cambió desde que se abrió el detalle")
    if origen is OrigenEvento.REPARTIDOR and conflicto_previo(sesion, parada_id, id_accion):
        raise TransicionInvalida("Esa acción del repartidor ya fue rechazada por conflicto")
    cobro = None
    if origen is OrigenEvento.REPARTIDOR and hacia is EstadoParada.ENTREGADA:
        # Se lee con la ruta ya bloqueada, por si cambió desde la primera consulta.
        sesion.refresh(parada, ["forma_pago"])
        if parada.forma_pago is FormaPago.EFECTIVO:
            if cobrado is None:
                raise CobroInvalido("Una entrega en efectivo requiere indicar si se cobró")
            cobro = Cobro.SI if cobrado else Cobro.NO
        elif cobrado is not None:
            raise CobroInvalido("El dato de cobro solo corresponde a entregas en efectivo")
    nuevos = []
    if (
        ruta.estado is EstadoRuta.PROGRAMADA
        and origen is OrigenEvento.REPARTIDOR
        and hacia in (EstadoParada.ENTREGADA, EstadoParada.NO_ENTREGADA, EstadoParada.LLEGANDO)
    ):
        nuevos = recorrido.salir(OrigenEvento.AUTOMATICO, recibido_en)
    if origen is OrigenEvento.REPARTIDOR and hacia is EstadoParada.LLEGANDO:
        # "Voy a esta" (RN-12 bis): no toca cobro ni nota.
        nuevos += recorrido.voy_a_esta(
            parada_id, recibido_en, ocurrido_en=ocurrido_en, id_accion=id_accion
        )
        return _guardar(sesion, ruta, recorrido, nuevos) if nuevos else []
    # Si el resultado es inválido, la salida aún existe solo en el recorrido en memoria.
    nuevos += recorrido.cambiar(
        parada_id,
        hacia,
        origen,
        recibido_en,
        usuario_id=usuario_id,
        motivo=motivo,
        ocurrido_en=ocurrido_en,
        id_accion=id_accion,
    )
    if cobro is not None:
        parada.cobro = cobro
    parada.nota_no_entrega = nota_no_entrega
    return _guardar(sesion, ruta, recorrido, nuevos)


def deshacer_accion(
    sesion: Session,
    parada_id: int,
    recibido_en: datetime,
    *,
    deshace: UUID,
    id_accion: UUID,
    ruta_autorizada: int | None = None,
    ocurrido_en: datetime | None = None,
) -> list[Evento]:
    """CU-15 (HU-11): deshace el toque `deshace` del repartidor; la parada vuelve a EN_CAMINO.

    Las reglas (la última acción de la ruta, una sola vez, 2 minutos, sin pisar a la oficina)
    las decide `Recorrido.deshacer`. Acá se guarda junto con lo que el toque había cargado en
    la parada: en efectivo el cobro vuelve a SIN_DATO (RN-13) y se borra la nota de
    no entrega. Con `id_accion` repetida en esta parada no escribe nada y devuelve [].
    """
    parada = _parada_autorizada(sesion, parada_id, ruta_autorizada)
    ruta, recorrido = _cargar(sesion, parada.ruta_id)
    if _ya_aplicada(sesion, parada_id, id_accion):
        return []
    if conflicto_previo(sesion, parada_id, id_accion):
        raise DeshacerEnConflicto("Ese deshacer ya fue rechazado por conflicto")
    nuevos = recorrido.deshacer(
        parada_id, deshace, recibido_en, ocurrido_en=ocurrido_en, id_accion=id_accion
    )
    sesion.refresh(parada, ["forma_pago"])
    if parada.forma_pago is FormaPago.EFECTIVO:
        parada.cobro = Cobro.SIN_DATO  # el "¿Cobraste?" se vuelve a preguntar al marcar
    parada.nota_no_entrega = None
    return _guardar(sesion, ruta, recorrido, nuevos)
