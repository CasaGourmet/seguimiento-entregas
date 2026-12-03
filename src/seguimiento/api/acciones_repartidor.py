"""Lo que el repartidor registra desde su link (HU-09; SRS CU-13, CU-14, CU-17, RN-13).

`POST /api/repartidor/{token}/paradas/{parada_id}/estado` registra el resultado de una parada
(ENTREGADA, con "¿Cobraste?" si es efectivo, o NO_ENTREGADA con motivo) y responde la ruta tal
como la ve el celular, con la siguiente parada ya en LLEGANDO (RN-12). Con `estado` LLEGANDO es
"Voy a esta" (RN-12 bis): el repartidor elige esa parada como la próxima y la que estaba
LLEGANDO vuelve a EN_CAMINO; si ya era la próxima responde 200 con `repetida` True.

Cómo debe tratar el celular cada respuesta (base para el deshacer de HU-11 y la cola sin señal
de HU-12):

- 200: aplicada. `repetida` es True si esa `id_accion` ya se había registrado (un reenvío): no
  se escribió nada nuevo y la ruta viene igual.
- 409: conflicto, el estado ya cambió (por ejemplo, la oficina cerró la parada) o la clave ya se
  usó en otra parada. La acción se descarta y se muestra el estado del servidor (CU-17 FA-1).
- 422: la acción está mal armada (falta el cobro en efectivo, cobro en otra forma de pago...).
  Reenviarla no sirve: se descarta.
- 404: el link ya no sirve.
- Sin respuesta o 5xx: no se sabe si llegó. Se reenvía con la MISMA `id_accion`.

`POST /api/repartidor/{token}/paradas/{parada_id}/deshacer` (HU-11, CU-15) deshace el toque cuya
clave viene en `deshace`, con su propia `id_accion`, y responde igual que el anterior. Solo vale
para la última acción de la ruta, una sola vez y dentro de los 2 minutos (con 30 s de tolerancia,
medidos con la hora de los dos toques, RN-20): si no se cumple, o si la oficina tocó la ruta
después, responde 409 con el motivo y no cambia nada. Con la cola sin señal (HU-12), un deshacer
de una acción que todavía no salió del celular no se envía: se borra la acción de la cola.
"""

from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import AwareDatetime, BaseModel, StrictBool, StringConstraints, model_validator

from seguimiento.api.limite import limitar_peticiones
from seguimiento.api.links import LINK_NO_DISPONIBLE
from seguimiento.api.paradas import AhoraDep, CambioDeParada, SesionDep
from seguimiento.api.vista_repartidor import recorrido_del_repartidor
from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.dominio.eventos import DeshacerEnConflicto
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.infra.servicio_alertas import registrar_conflicto
from seguimiento.infra.servicio_links import buscar_ruta_por_token
from seguimiento.infra.servicio_recorrido import (
    ClaveDeAccionUsada,
    CobroInvalido,
    cambiar_estado,
    deshacer_accion,
)

router = APIRouter(
    prefix="/api/repartidor",
    tags=["repartidor"],
    dependencies=[Depends(limitar_peticiones)],
)


class ResultadoDeEntrega(CambioDeParada):
    # LLEGANDO es "Voy a esta" (RN-12 bis): elige esta parada como la próxima.
    estado: Literal[EstadoParada.ENTREGADA, EstadoParada.NO_ENTREGADA, EstadoParada.LLEGANDO]
    cobrado: StrictBool | None = None
    nota: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
        | None
    ) = None

    @model_validator(mode="after")
    def _revisar_detalles(self) -> Self:
        if self.motivo is MotivoNoEntrega.OTRO and self.nota is None:
            raise ValueError("El motivo Otro exige una nota")
        if self.estado is EstadoParada.ENTREGADA and self.nota is not None:
            raise ValueError("La nota solo corresponde a una no entrega")
        if self.estado is not EstadoParada.ENTREGADA and self.cobrado is not None:
            raise ValueError("El cobro solo corresponde a una entrega")
        if self.estado is EstadoParada.LLEGANDO and self.nota is not None:
            raise ValueError("La nota solo corresponde a una no entrega")
        return self


@router.post("/{token}/paradas/{parada_id}/estado")
def post_resultado_de_entrega(
    token: str,
    parada_id: int,
    cuerpo: ResultadoDeEntrega,
    sesion: SesionDep,
    ahora: AhoraDep,
    response: Response,
) -> dict[str, Any]:
    """Registra el resultado de una parada de esa ruta (y su salida, si corresponde)."""
    ruta = buscar_ruta_por_token(sesion, token, ahora)
    if ruta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, LINK_NO_DISPONIBLE)
    try:
        eventos = cambiar_estado(
            sesion,
            parada_id,
            cuerpo.estado,
            OrigenEvento.REPARTIDOR,
            ahora,
            ruta_autorizada=ruta.id,
            cobrado=cuerpo.cobrado,
            motivo=cuerpo.motivo,
            nota_no_entrega=cuerpo.nota,
            ocurrido_en=cuerpo.ocurrido_en,
            id_accion=cuerpo.id_accion,
        )
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, LINK_NO_DISPONIBLE) from error
    except CobroInvalido as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    except TransicionInvalida as error:
        if not isinstance(error, ClaveDeAccionUsada):
            registrar_conflicto(
                sesion, parada_id, cuerpo.id_accion, cuerpo.estado.value, ahora, cuerpo.ocurrido_en
            )
            sesion.commit()
        else:
            sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return {"repetida": not eventos, **recorrido_del_repartidor(sesion, ruta)}


class Deshacer(BaseModel):
    id_accion: UUID  # clave de este toque de "Deshacer" (un reenvío no lo duplica, CU-17)
    deshace: UUID  # clave del toque que se deshace
    ocurrido_en: AwareDatetime | None = None  # hora del celular (RN-20)


@router.post("/{token}/paradas/{parada_id}/deshacer")
def post_deshacer(
    token: str,
    parada_id: int,
    cuerpo: Deshacer,
    sesion: SesionDep,
    ahora: AhoraDep,
    response: Response,
) -> dict[str, Any]:
    """Deshace la última acción del repartidor: la parada vuelve a EN_CAMINO (CU-15)."""
    ruta = buscar_ruta_por_token(sesion, token, ahora)
    if ruta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, LINK_NO_DISPONIBLE)
    try:
        eventos = deshacer_accion(
            sesion,
            parada_id,
            ahora,
            deshace=cuerpo.deshace,
            id_accion=cuerpo.id_accion,
            ruta_autorizada=ruta.id,
            ocurrido_en=cuerpo.ocurrido_en,
        )
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, LINK_NO_DISPONIBLE) from error
    except DeshacerEnConflicto as error:
        registrar_conflicto(
            sesion, parada_id, cuerpo.id_accion, "DESHACER", ahora, cuerpo.ocurrido_en
        )
        sesion.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    except TransicionInvalida as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return {"repetida": not eventos, **recorrido_del_repartidor(sesion, ruta)}
