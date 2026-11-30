"""Cambio de estado de una parada y su historial (TT-10; SRS RF-28, RF-31, CU-13..CU-15).

Es el núcleo. HU-01 lo cuelga de `/api/panel/...` detrás de la sesión (en `main.py`): ahí el
servidor fija `origen=PANEL` y el `usuario_id` de quien inició sesión, y lo que venga en el
cuerpo se ignora. El repartidor registra el resultado con el link de su ruta (HU-04 y HU-06).

Las reglas (transiciones, RN-12, ventana del deshacer, idempotencia) viven en el dominio y en
`servicio_recorrido`; acá solo se traduce HTTP <-> servicio y se confirma la transacción.
"""

from datetime import UTC, date, datetime
from typing import Annotated, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import AwareDatetime, BaseModel, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import exigir_sesion_api
from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.dominio.eventos import hora_efectiva
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Evento, Parada, Ruta, Usuario
from seguimiento.infra.servicio_alertas import detalle_alerta
from seguimiento.infra.servicio_recorrido import cambiar_estado

router = APIRouter(prefix="/api/panel/paradas", tags=["paradas"])


def ahora() -> datetime:
    """Hora de recepción (RN-20). Se puede reemplazar en las pruebas."""
    return datetime.now(UTC)


class CambioDeParada(BaseModel):
    estado: EstadoParada
    # NO_ENTREGADA exige motivo; los demás estados no lo llevan (CU-14).
    motivo: MotivoNoEntrega | None = None
    # Hora del celular (RN-20), con zona horaria.
    ocurrido_en: AwareDatetime | None = None
    # UUID que genera el celular por acción: un reenvío no duplica el evento (CU-17).
    id_accion: UUID | None = None

    @model_validator(mode="after")
    def _revisar_motivo(self) -> Self:
        if (self.estado is EstadoParada.NO_ENTREGADA) != (self.motivo is not None):
            raise ValueError("El motivo es obligatorio en NO_ENTREGADA y no va en los demás")
        return self


class CambioDeEstado(CambioDeParada):
    origen: OrigenEvento
    usuario_id: int | None = None
    estado_esperado: EstadoParada | None = None
    nota: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
        | None
    ) = None

    @model_validator(mode="after")
    def _revisar_origen(self) -> Self:
        if self.origen not in (OrigenEvento.PANEL, OrigenEvento.REPARTIDOR):
            raise ValueError("El origen debe ser PANEL o REPARTIDOR")
        if self.motivo is MotivoNoEntrega.OTRO and self.nota is None:
            raise ValueError("El motivo Otro exige una nota")
        if self.nota is not None and self.estado is not EstadoParada.NO_ENTREGADA:
            raise ValueError("La nota solo corresponde a una no entrega")
        return self


class CambioRegistrado(BaseModel):
    parada_id: int
    estado_anterior: EstadoParada | None
    estado_nuevo: EstadoParada
    origen: OrigenEvento
    hora: datetime


class Resultado(BaseModel):
    parada_id: int
    estado: EstadoParada
    repetida: bool  # True: esa acción ya estaba aplicada y no se hizo nada nuevo
    cambios: list[CambioRegistrado]  # el pedido + lo que dispara RN-12 (otra parada a LLEGANDO)


class EventoHistorial(BaseModel):
    estado_anterior: EstadoParada | None
    estado_nuevo: EstadoParada
    origen: OrigenEvento
    usuario_id: int | None
    motivo: MotivoNoEntrega | None
    hora: datetime  # la del celular si es válida (RN-20), si no la de recepción
    recibido_en: datetime
    # Reimportación (CU-03): campos de datos que cambiaron; el estado anterior y el nuevo coinciden.
    campos_cambiados: list[str] = []
    detalle: str | None = None


def _hora(evento: Evento, fecha_ruta: date) -> datetime:
    return hora_efectiva(evento.ocurrido_en, evento.recibido_en, fecha_ruta)


SesionDep = Annotated[Session, Depends(get_session)]
AhoraDep = Annotated[datetime, Depends(ahora)]
UsuarioDep = Annotated[Usuario, Depends(exigir_sesion_api)]


@router.post("/{parada_id}/estado")
def post_estado(
    parada_id: int,
    cuerpo: CambioDeEstado,
    sesion: SesionDep,
    recibido_en: AhoraDep,
    usuario: UsuarioDep,
) -> Resultado:
    """Entregar, no entregar, deshacer o corregir: mueve la parada y aplica RN-12."""
    try:
        eventos = cambiar_estado(
            sesion,
            parada_id,
            cuerpo.estado,
            OrigenEvento.PANEL,  # lo fija el servidor, no el cuerpo
            recibido_en,
            usuario_id=usuario.id,
            motivo=cuerpo.motivo,
            nota_no_entrega=cuerpo.nota,
            estado_esperado=cuerpo.estado_esperado,
            ocurrido_en=cuerpo.ocurrido_en,
            id_accion=cuerpo.id_accion,
        )
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except TransicionInvalida as error:
        # Incluye "ya no se puede deshacer": el celular descarta la acción (CU-17 FA-1).
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    parada = sesion.get(Parada, parada_id)
    assert parada is not None
    ruta = sesion.get(Ruta, parada.ruta_id)
    assert ruta is not None
    return Resultado(
        parada_id=parada_id,
        estado=parada.estado,
        repetida=not eventos,
        cambios=[
            CambioRegistrado(
                parada_id=e.parada_id,
                estado_anterior=e.estado_anterior,
                estado_nuevo=e.estado_nuevo,
                origen=e.origen,
                hora=_hora(e, ruta.fecha),
            )
            for e in eventos
        ],
    )


@router.get("/{parada_id}/historial")
def get_historial(parada_id: int, sesion: SesionDep) -> list[EventoHistorial]:
    """RF-28: todos los eventos de la parada, del primero al último."""
    parada = sesion.get(Parada, parada_id)
    if parada is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No existe la parada {parada_id}")
    ruta = sesion.get(Ruta, parada.ruta_id)
    assert ruta is not None
    eventos = sesion.scalars(
        select(Evento).where(Evento.parada_id == parada_id).order_by(Evento.id)
    ).all()
    return [
        EventoHistorial(
            estado_anterior=e.estado_anterior,
            estado_nuevo=e.estado_nuevo,
            origen=e.origen,
            usuario_id=e.usuario_id,
            motivo=e.motivo,
            hora=_hora(e, ruta.fecha),
            recibido_en=e.recibido_en,
            campos_cambiados=list(e.datos.get("cambios", [])),
            detalle=detalle_alerta(e.datos),
        )
        for e in eventos
    ]
