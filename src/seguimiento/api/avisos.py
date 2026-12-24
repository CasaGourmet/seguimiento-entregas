"""Avisos al cliente desde el panel (HU-13, HU-13c; SRS CU-07, RF-23, RF-24, RN-22, §14.2).

Ruta sin salir: aviso de "en preparación". Ruta en camino: aviso de "salió". Uno por parada.

Todo vive detrás de la sesión del panel (RF-01) y los cambios exigen CSRF:

- `GET  /api/panel/avisos/rutas/{id}`: avisos pendientes de la ruta, en orden de parada.
- `POST /api/panel/avisos/paradas/{id}/enviar`: registra el envío y devuelve el link de
  WhatsApp Web (web.whatsapp.com) con el texto de RN-16 y el link de seguimiento del cliente.
  El mensaje lo manda una persona.
- `POST /api/panel/avisos/paradas/{id}/mensaje`: devuelve el link de seguimiento y el texto del
  aviso para copiarlos a mano (teléfono faltante o mal cargado). No marca nada como enviado.
- `POST /api/panel/avisos/paradas/{id}/desmarcar`: vuelve la parada a pendiente (CU-07 FA-1).
- `POST /api/panel/avisos/paradas/{id}/confirmar-kommo`: registra la confirmación del operador.
- `PUT  /api/panel/avisos/paradas/{id}/activo`: activa o desactiva el aviso (RF-24).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from seguimiento.api.acceso import RelojDep, SesionDep, exigir_sesion_api
from seguimiento.dominio.tiempo import a_art
from seguimiento.infra.config import get_settings
from seguimiento.infra.modelos import Usuario
from seguimiento.infra.servicio_avisos import (
    AvisoNoDisponible,
    avisos_pendientes,
    cambiar_aviso_activo,
    confirmar_envio_kommo,
    desmarcar_enviado,
    enviar_aviso,
    mensaje_de_parada,
)

router = APIRouter(prefix="/api/panel/avisos", tags=["avisos"])
UsuarioDep = Annotated[Usuario, Depends(exigir_sesion_api)]


class CambioActivo(BaseModel):
    activo: bool


@router.get("/rutas/{ruta_id}")
def get_pendientes(
    ruta_id: int, sesion: SesionDep, ahora: RelojDep, response: Response
) -> dict[str, Any]:
    """Lista "Avisos pendientes" de la ruta (RF-23)."""
    try:
        pendientes = avisos_pendientes(sesion, ruta_id, ahora)
    except LookupError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return {
        "ruta_id": ruta_id,
        "total": len(pendientes),
        "pendientes": [
            {
                "parada_id": p.parada_id,
                "orden": p.orden,
                "hora": None if p.hora is None else f"{p.hora:%H:%M}",
                "cliente": p.cliente,
                "localidad": p.localidad,
                "estado": p.estado.value,
                "franja": p.franja,
                "tipo": p.tipo.value,
            }
            for p in pendientes
        ],
    }


@router.post("/paradas/{parada_id}/enviar")
def post_enviar(
    parada_id: int, sesion: SesionDep, ahora: RelojDep, usuario: UsuarioDep, response: Response
) -> dict[str, str]:
    """Deja el aviso como enviado y devuelve el link de WhatsApp para abrir (CU-07)."""
    try:
        aviso = enviar_aviso(sesion, parada_id, ahora, get_settings().base_publica, usuario.id)
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except AvisoNoDisponible as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return {
        "url_whatsapp": aviso.url_whatsapp,
        "texto": aviso.texto,
        "enviado": f"{a_art(aviso.enviado_en):%H:%M}",
        "tipo": aviso.tipo.value,
    }


@router.post("/paradas/{parada_id}/mensaje")
def post_mensaje(
    parada_id: int, sesion: SesionDep, ahora: RelojDep, _usuario: UsuarioDep, response: Response
) -> dict[str, Any]:
    """Link de seguimiento y texto del aviso, para copiarlos (no marca el aviso como enviado).

    Es POST y pide CSRF porque, si la parada todavía no tenía link, lo crea. El link viaja solo
    en esta respuesta (nunca en el tablero ni en la ruta de la URL, así no queda en los logs).
    """
    try:
        m = mensaje_de_parada(sesion, parada_id, ahora, get_settings().base_publica)
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except AvisoNoDisponible as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return {
        "url_seguimiento": m.url_seguimiento,
        "texto": m.texto,
        "tipo": None if m.tipo is None else m.tipo.value,
        "tiene_telefono": m.tiene_telefono,
    }


@router.post("/paradas/{parada_id}/desmarcar", status_code=status.HTTP_204_NO_CONTENT)
def post_desmarcar(parada_id: int, sesion: SesionDep) -> None:
    """La parada vuelve a "Avisos pendientes" (CU-07 FA-1)."""
    try:
        desmarcar_enviado(sesion, parada_id)
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except AvisoNoDisponible as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@router.post("/paradas/{parada_id}/confirmar-kommo", status_code=status.HTTP_204_NO_CONTENT)
def post_confirmar_kommo(
    parada_id: int, sesion: SesionDep, ahora: RelojDep, usuario: UsuarioDep
) -> None:
    try:
        confirmar_envio_kommo(sesion, parada_id, ahora, usuario.id)
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except AvisoNoDisponible as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@router.put("/paradas/{parada_id}/activo", status_code=status.HTTP_204_NO_CONTENT)
def put_activo(parada_id: int, cambio: CambioActivo, sesion: SesionDep) -> None:
    """Activa o desactiva el aviso de la parada antes de enviarlo (RF-24)."""
    try:
        cambiar_aviso_activo(sesion, parada_id, cambio.activo)
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except AvisoNoDisponible as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
