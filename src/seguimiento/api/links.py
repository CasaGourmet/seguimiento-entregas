"""Link del repartidor (HU-06; SRS RF-15, RF-35, CU-06, RN-15, RN-17, RNF-17, RNF-18).

- `POST /api/rutas/{id}/link-repartidor`: lo usa el panel. HU-01 lo protege con la sesión
  (se engancha en `main.py`).
- `GET /api/rutas/{id}/link-repartidor`: el link vigente, para volver a copiarlo o mandarlo sin
  regenerarlo (así no se rompe el que el repartidor ya tiene). Sin link vigente, 404 SIN_LINK.
- `POST /api/rutas/{id}/link-repartidor/anular`: revoca el link al instante, sin crear otro
  (por ejemplo, si se mandó a otra persona). Sin link vigente, 409 SIN_LINK.
- `GET /api/repartidor/{token}/ruta`: lo usa el celular del repartidor; el token es la credencial.
  Sin token válido responde siempre lo mismo, sea inexistente, vencido o revocado (RNF-18).

El resultado de cada parada (entregada o no) se registra en `acciones_repartidor` (HU-09).
"""

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from seguimiento.api.limite import limitar_peticiones
from seguimiento.api.paradas import AhoraDep, SesionDep
from seguimiento.dominio.entidades import EstadoParada
from seguimiento.dominio.links import texto_repartidor, url_repartidor, url_whatsapp
from seguimiento.dominio.tiempo import a_art
from seguimiento.infra.config import get_settings
from seguimiento.infra.modelos import LinkAcceso, Parada, Ruta
from seguimiento.infra.servicio_links import (
    LinkYaExiste,
    RutaYaPaso,
    anular_links_repartidor,
    buscar_ruta_por_token,
    crear_link_repartidor,
    link_vigente_de_ruta,
)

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
    whatsapp_url: str  # WhatsApp Web sin número y con el texto cargado
    vence_en: datetime
    reemplazo: bool  # True si revocó un link anterior
    repartidor: str
    creado: str  # HH:MM en Argentina, para mostrar "creado a las ..."
    vence: str  # "23:59 del dd/mm", para avisar hasta cuándo sirve


class LinksAnulados(BaseModel):
    anulados: int


class RutaDelRepartidor(BaseModel):
    ruta_id: int
    fecha: date
    repartidor: str
    entregas: int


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
    return _armar(sesion, ruta, creado.link, reemplazo=creado.reemplazo)


@panel.get("/{ruta_id}/link-repartidor")
def get_link_repartidor(
    ruta_id: int, sesion: SesionDep, ahora: AhoraDep, response: Response
) -> LinkGenerado:
    """El link vigente de la ruta, tal cual se generó. No crea ni revoca nada."""
    ruta = sesion.get(Ruta, ruta_id)
    if ruta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No existe la ruta {ruta_id}")
    link = link_vigente_de_ruta(sesion, ruta_id, ahora)
    if link is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {"codigo": "SIN_LINK", "mensaje": "Esta ruta no tiene un link activo"},
        )
    response.headers["Cache-Control"] = "no-store"
    return _armar(sesion, ruta, link, reemplazo=False)


@panel.post("/{ruta_id}/link-repartidor/anular")
def post_anular_link(ruta_id: int, sesion: SesionDep, ahora: AhoraDep) -> LinksAnulados:
    """Deja sin efecto el link de la ruta ya mismo. Para volver a dar acceso, se crea otro."""
    try:
        anulados = anular_links_repartidor(sesion, ruta_id, ahora)
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    if not anulados:
        sesion.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"codigo": "SIN_LINK", "mensaje": "Esta ruta no tenía un link activo"},
        )
    sesion.commit()
    return LinksAnulados(anulados=anulados)


def _armar(sesion: Session, ruta: Ruta, link: LinkAcceso, *, reemplazo: bool) -> LinkGenerado:
    url = url_repartidor(get_settings().base_publica, link.token)
    texto = texto_repartidor(ruta.repartidor, _entregas(sesion, ruta.id), url)
    assert link.vence_en is not None
    return LinkGenerado(
        url=url,
        texto=texto,
        whatsapp_url=url_whatsapp(texto),
        vence_en=link.vence_en,
        reemplazo=reemplazo,
        repartidor=ruta.repartidor,
        creado=f"{a_art(link.creado_en):%H:%M}",
        vence=f"{a_art(link.vence_en):%H:%M} del {a_art(link.vence_en):%d/%m}",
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
