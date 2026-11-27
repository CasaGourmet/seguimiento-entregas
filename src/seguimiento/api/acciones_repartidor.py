"""Lo que el repartidor registra desde su link (HU-09; SRS CU-13, CU-14, CU-17, RN-13).

`POST /api/repartidor/{token}/paradas/{parada_id}/estado` registra el resultado de una parada
(ENTREGADA, con "¿Cobraste?" si es efectivo, o NO_ENTREGADA con motivo) y responde la ruta tal
como la ve el celular, con la siguiente parada ya en LLEGANDO (RN-12).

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
"""

from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import StrictBool, StringConstraints, model_validator

from seguimiento.api.limite import limitar_peticiones
from seguimiento.api.links import LINK_NO_DISPONIBLE
from seguimiento.api.paradas import AhoraDep, CambioDeParada, SesionDep
from seguimiento.api.vista_repartidor import recorrido_del_repartidor
from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.infra.servicio_links import buscar_ruta_por_token
from seguimiento.infra.servicio_recorrido import CobroInvalido, cambiar_estado

router = APIRouter(
    prefix="/api/repartidor",
    tags=["repartidor"],
    dependencies=[Depends(limitar_peticiones)],
)


class ResultadoDeEntrega(CambioDeParada):
    estado: Literal[EstadoParada.ENTREGADA, EstadoParada.NO_ENTREGADA]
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
        if self.estado is EstadoParada.NO_ENTREGADA and self.cobrado is not None:
            raise ValueError("El cobro solo corresponde a una entrega")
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
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return {"repetida": not eventos, **recorrido_del_repartidor(sesion, ruta)}
