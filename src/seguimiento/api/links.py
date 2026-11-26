"""Link del repartidor (HU-06; SRS RF-15, RF-35, CU-06, RN-15, RN-17, RNF-17, RNF-18).

- `POST /api/rutas/{id}/link-repartidor`: lo usa el panel. HU-01 lo protege con la sesión
  (se engancha en `main.py`).
- `GET /api/repartidor/{token}/ruta`: lo usa el celular del repartidor; el token es la credencial.
  Sin token válido responde siempre lo mismo, sea inexistente, vencido o revocado (RNF-18).
"""

from datetime import date, datetime
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, StrictBool, StringConstraints, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from seguimiento.api.limite import limitar_peticiones
from seguimiento.api.paradas import AhoraDep, CambioDeParada, SesionDep
from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.dominio.links import texto_repartidor, url_repartidor, url_whatsapp
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.infra.config import get_settings
from seguimiento.infra.modelos import Parada, Ruta
from seguimiento.infra.servicio_links import (
    LinkYaExiste,
    RutaYaPaso,
    buscar_ruta_por_token,
    crear_link_repartidor,
)
from seguimiento.infra.servicio_recorrido import CobroInvalido, cambiar_estado

panel = APIRouter(prefix="/api/rutas", tags=["link del repartidor"])
repartidor = APIRouter(
    prefix="/api/repartidor",
    tags=["repartidor"],
    dependencies=[Depends(limitar_peticiones)],
)

LINK_NO_DISPONIBLE = "Link no disponible"


class PedidoDeLink(BaseModel):
    # CU-06 FA-1: si ya había un link, el panel pregunta y reenvía con reemplazar=True.
    reemplazar: bool = False


class LinkGenerado(BaseModel):
    url: str
    texto: str  # el mensaje de RN-17, para mostrarlo
    whatsapp_url: str  # wa.me sin número y con el texto cargado
    vence_en: datetime
    reemplazo: bool  # True si revocó un link anterior


class RutaDelRepartidor(BaseModel):
    ruta_id: int
    fecha: date
    repartidor: str
    entregas: int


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


def _entregas(sesion: Session, ruta_id: int) -> int:
    """Paradas de la ruta sin contar las QUITADAS."""
    return (
        sesion.scalar(
            select(func.count())
            .select_from(Parada)
            .where(Parada.ruta_id == ruta_id, Parada.estado != EstadoParada.QUITADA)
        )
        or 0
    )


@panel.post("/{ruta_id}/link-repartidor", status_code=status.HTTP_201_CREATED)
def post_link_repartidor(
    ruta_id: int,
    sesion: SesionDep,
    ahora: AhoraDep,
    pedido: PedidoDeLink | None = None,
) -> LinkGenerado:
    """Crea (o regenera) el link de la ruta y arma el mensaje para WhatsApp."""
    try:
        creado = crear_link_repartidor(
            sesion, ruta_id, ahora, reemplazar=bool(pedido and pedido.reemplazar)
        )
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except LinkYaExiste as error:
        sesion.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"codigo": "LINK_YA_EXISTE", "mensaje": str(error)}
        ) from error
    except RutaYaPaso as error:
        sesion.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"codigo": "RUTA_YA_PASO", "mensaje": str(error)}
        ) from error
    ruta = sesion.get(Ruta, ruta_id)
    assert ruta is not None
    url = url_repartidor(get_settings().base_publica, creado.link.token)
    texto = texto_repartidor(ruta.repartidor, _entregas(sesion, ruta_id), url)
    assert creado.link.vence_en is not None
    return LinkGenerado(
        url=url,
        texto=texto,
        whatsapp_url=url_whatsapp(texto),
        vence_en=creado.link.vence_en,
        reemplazo=creado.reemplazo,
    )


@repartidor.get("/{token}/ruta")
def get_ruta(
    token: str, sesion: SesionDep, ahora: AhoraDep, response: Response
) -> RutaDelRepartidor:
    """La ruta a la que da acceso el link. Cualquier link inválido responde igual."""
    ruta = buscar_ruta_por_token(sesion, token, ahora)
    if ruta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, LINK_NO_DISPONIBLE)
    response.headers["Cache-Control"] = "no-store"
    return RutaDelRepartidor(
        ruta_id=ruta.id,
        fecha=ruta.fecha,
        repartidor=ruta.repartidor,
        entregas=_entregas(sesion, ruta.id),
    )


@repartidor.post("/{token}/paradas/{parada_id}/estado", status_code=status.HTTP_204_NO_CONTENT)
def post_resultado_de_entrega(
    token: str, parada_id: int, cuerpo: ResultadoDeEntrega, sesion: SesionDep, ahora: AhoraDep
) -> None:
    """Registra el resultado de una parada de esa ruta y, si corresponde, su salida."""
    ruta = buscar_ruta_por_token(sesion, token, ahora)
    if ruta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, LINK_NO_DISPONIBLE)
    try:
        cambiar_estado(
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
