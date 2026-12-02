"""Links de acceso del repartidor: crear, regenerar, anular y validar (HU-06; SRS RN-15, CU-06).

Igual que `servicio_recorrido`, NO hace commit: lo confirma quien lo llama.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import TipoLink
from seguimiento.dominio.links import generar_token, link_vigente, vencimiento_repartidor
from seguimiento.infra.modelos import LinkAcceso, Ruta


class LinkYaExiste(Exception):
    """Ya hay un link vigente: hay que confirmar el reemplazo (CU-06 FA-1)."""


class RutaYaPaso(Exception):
    """El día de la ruta ya terminó: un link nuevo nacería vencido (RN-15)."""


@dataclass(frozen=True)
class LinkCreado:
    link: LinkAcceso
    reemplazo: bool  # True si revocó uno anterior


def _vigentes(sesion: Session, ruta_id: int, ahora: datetime) -> list[LinkAcceso]:
    links = sesion.scalars(
        select(LinkAcceso).where(
            LinkAcceso.tipo == TipoLink.REPARTIDOR, LinkAcceso.ruta_id == ruta_id
        )
    )
    return [x for x in links if link_vigente(x.vence_en, x.revocado_en, ahora)]


def crear_link_repartidor(
    sesion: Session, ruta_id: int, ahora: datetime, *, reemplazar: bool = False
) -> LinkCreado:
    """Crea el link de la ruta; si hay uno vigente exige `reemplazar` y lo revoca al instante."""
    ruta = sesion.get(Ruta, ruta_id)
    if ruta is None:
        raise LookupError(f"No existe la ruta {ruta_id}")
    vence_en = vencimiento_repartidor(ruta.fecha)
    if ahora > vence_en:
        raise RutaYaPaso("La ruta es de un día anterior: ya no se puede generar su link")
    anteriores = _vigentes(sesion, ruta_id, ahora)
    if anteriores and not reemplazar:
        raise LinkYaExiste("La ruta ya tiene un link vigente")
    for anterior in anteriores:
        anterior.revocado_en = ahora
    link = LinkAcceso(
        tipo=TipoLink.REPARTIDOR,
        token=generar_token(),
        ruta_id=ruta_id,
        creado_en=ahora,
        vence_en=vence_en,
    )
    sesion.add(link)
    sesion.flush()
    return LinkCreado(link=link, reemplazo=bool(anteriores))


def link_vigente_de_ruta(sesion: Session, ruta_id: int, ahora: datetime) -> LinkAcceso | None:
    """El link que hoy sirve para la ruta (el más nuevo), o None si no hay ninguno."""
    vigentes = _vigentes(sesion, ruta_id, ahora)
    return max(vigentes, key=lambda x: (x.creado_en, x.id)) if vigentes else None


def anular_links_repartidor(sesion: Session, ruta_id: int, ahora: datetime) -> int:
    """Revoca al instante los links vigentes de la ruta. Devuelve cuántos anuló."""
    if sesion.get(Ruta, ruta_id) is None:
        raise LookupError(f"No existe la ruta {ruta_id}")
    vigentes = _vigentes(sesion, ruta_id, ahora)
    for link in vigentes:
        link.revocado_en = ahora
    sesion.flush()
    return len(vigentes)


def links_vigentes_por_ruta(
    sesion: Session, ruta_ids: list[int], ahora: datetime
) -> dict[int, datetime]:
    """Para el tablero: ruta -> hora de creación de su link vigente. Una sola consulta."""
    if not ruta_ids:
        return {}
    links = sesion.scalars(
        select(LinkAcceso).where(
            LinkAcceso.tipo == TipoLink.REPARTIDOR, LinkAcceso.ruta_id.in_(ruta_ids)
        )
    )
    creados: dict[int, datetime] = {}
    for link in links:
        if link.ruta_id is None or not link_vigente(link.vence_en, link.revocado_en, ahora):
            continue
        anterior = creados.get(link.ruta_id)
        if anterior is None or link.creado_en > anterior:
            creados[link.ruta_id] = link.creado_en
    return creados


def buscar_ruta_por_token(sesion: Session, token: str, ahora: datetime) -> Ruta | None:
    """La ruta a la que da acceso el token, o None si no existe, venció o se revocó.

    Los tres casos son indistinguibles para quien llama (RNF-18).
    """
    link = sesion.scalars(
        select(LinkAcceso).where(LinkAcceso.token == token, LinkAcceso.tipo == TipoLink.REPARTIDOR)
    ).one_or_none()
    if link is None or link.ruta_id is None:
        return None
    if not link_vigente(link.vence_en, link.revocado_en, ahora):
        return None
    return sesion.get(Ruta, link.ruta_id)
