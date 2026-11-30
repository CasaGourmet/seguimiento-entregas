"""Eventos de una parada (SRS §10.3, RN-20). Inmutables: corregir es agregar otro evento."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import UUID

from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.dominio.maquina_estados import TransicionInvalida, validar_transicion
from seguimiento.dominio.tiempo import ART, a_utc


@dataclass(frozen=True, slots=True)
class Evento:
    parada_id: int
    estado_anterior: EstadoParada | None
    estado_nuevo: EstadoParada
    origen: OrigenEvento
    usuario_id: int | None
    motivo: MotivoNoEntrega | None
    ocurrido_en: datetime | None  # hora del celular tal como llegó (RN-20); se guarda siempre
    recibido_en: datetime  # hora de recepción en el servidor (RN-20)
    hora: datetime  # hora del evento que se muestra: la del celular si es válida, si no la otra
    id_accion: UUID | None = None  # clave de idempotencia de la acción del celular (CU-17)


# CU-15: el repartidor puede deshacer hasta 2 minutos después de su acción, medidos con la hora
# de los eventos (RN-20). La tolerancia absorbe el desvío entre el botón del celular y la red.
VENTANA_DESHACER = timedelta(minutes=2)
TOLERANCIA_DESHACER = timedelta(seconds=30)

_CERRADAS = (EstadoParada.ENTREGADA, EstadoParada.NO_ENTREGADA)


class DeshacerNoPermitido(TransicionInvalida):
    """El repartidor ya no puede deshacer: pasó la ventana o el panel corrigió el estado."""


class DeshacerEnConflicto(DeshacerNoPermitido):
    """Otra acción válida cambió la ruta antes de recibir el deshacer."""


def hora_efectiva(
    ocurrido_en: datetime | None, recibido_en: datetime, fecha_ruta: date
) -> datetime:
    """RN-20: hora del celular si cae entre las 00:00 ART de la ruta y la recepción (inclusive)."""
    recibido = a_utc(recibido_en)
    if ocurrido_en is None:
        return recibido
    celular = a_utc(ocurrido_en)
    desde = a_utc(datetime.combine(fecha_ruta, time(0, 0), tzinfo=ART))
    if desde <= celular <= recibido:
        return celular
    return recibido


def estado_actual(eventos: Sequence[Evento]) -> EstadoParada | None:
    """El estado de una parada es el estado_nuevo de su último evento (§10.3)."""
    return eventos[-1].estado_nuevo if eventos else None


def crear_evento(
    historial: Sequence[Evento],
    *,
    parada_id: int,
    hacia: EstadoParada,
    origen: OrigenEvento,
    recibido_en: datetime,
    fecha_ruta: date,
    usuario_id: int | None = None,
    motivo: MotivoNoEntrega | None = None,
    ocurrido_en: datetime | None = None,
    id_accion: UUID | None = None,
) -> Evento:
    """Valida la transición contra el historial y devuelve el evento (sin guardarlo)."""
    anterior = estado_actual(historial)
    validar_transicion(anterior, hacia, origen, motivo)
    hora = hora_efectiva(ocurrido_en, recibido_en, fecha_ruta)
    if origen is OrigenEvento.REPARTIDOR and anterior in _CERRADAS:
        _validar_deshacer(historial[-1], hora)
    return Evento(
        parada_id=parada_id,
        estado_anterior=anterior,
        estado_nuevo=hacia,
        origen=origen,
        usuario_id=usuario_id,
        motivo=motivo,
        ocurrido_en=None if ocurrido_en is None else a_utc(ocurrido_en),
        recibido_en=a_utc(recibido_en),
        hora=hora,
        id_accion=id_accion,
    )


def _validar_deshacer(cierre: Evento, hora: datetime) -> None:
    """CU-15: el repartidor solo deshace su propia acción y dentro de la ventana."""
    if cierre.origen is not OrigenEvento.REPARTIDOR:
        raise DeshacerNoPermitido(
            "El estado lo cambió el panel: el repartidor ya no puede deshacer"
        )
    if hora - cierre.hora > VENTANA_DESHACER + TOLERANCIA_DESHACER:
        raise DeshacerNoPermitido("Pasaron más de 2 minutos: ya no se puede deshacer")
