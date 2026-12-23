"""Vista previa y sincronización manual de links vigentes de una ruta."""

import hmac
import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timedelta
from threading import Lock
from time import monotonic, time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import RelojDep, SesionDep, TokenDep, exigir_sesion_api
from seguimiento.dominio.entidades import EstadoParada
from seguimiento.dominio.franja import calcular_franja
from seguimiento.dominio.seguimiento import url_seguimiento
from seguimiento.dominio.telefono import normalizar_telefono
from seguimiento.dominio.tipo_cliente import GrupoAviso, grupo_de
from seguimiento.infra.config import get_settings
from seguimiento.infra.kommo import BASE_KOMMO, ErrorKommo, FilaKommo, Kommo, PedidoKommo, preparar
from seguimiento.infra.modelos import Parada, Pedido, Ruta
from seguimiento.infra.servicio_estado_kommo import guardar_resultado_kommo
from seguimiento.infra.servicio_seguimiento import (
    link_de_seguimiento,
    link_vigente_de_parada,
    parada_admite_seguimiento,
)

router = APIRouter(
    prefix="/api/panel/tablero/rutas/{ruta_id}/kommo",
    tags=["kommo"],
    dependencies=[Depends(exigir_sesion_api)],
)
# El servicio corre con un único proceso de Uvicorn. Serializa las operaciones del panel
# para respetar el límite compartido de Kommo y evitar que dos confirmaciones se pisen.
_en_curso = Lock()
_VIGENCIA_PREVIA = 600
_CAMBIO = "La ruta o las coincidencias cambiaron. Volvé a abrir la vista previa."


class Confirmacion(BaseModel):
    vence: int
    firma: str = Field(pattern=r"^[a-f0-9]{64}$")


def _pedidos(
    sesion: Session,
    ruta_id: int,
    ahora: datetime,
    base_publica: str,
    *,
    generar_faltantes: bool = False,
) -> list[PedidoKommo]:
    ruta = sesion.get(Ruta, ruta_id, with_for_update=generar_faltantes)
    if ruta is None:
        raise HTTPException(404, "No existe la ruta.")
    filas = sesion.execute(
        select(Parada, Pedido)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .join(Ruta, Ruta.id == Parada.ruta_id)
        .where(Ruta.fecha == ruta.fecha, Parada.estado != EstadoParada.QUITADA)
        .order_by(Parada.orden, Parada.id)
    ).all()
    telefonos = {pedido.id: normalizar_telefono(pedido.telefono) for _, pedido in filas}
    repeticiones = Counter(telefonos[p.id] for _, p in filas)
    pedidos = []
    for parada, pedido in filas:
        if parada.ruta_id != ruta_id:
            continue
        aplica = grupo_de(parada.tipo_cliente) is GrupoAviso.AUTOMATICO
        link = link_vigente_de_parada(sesion, parada.id, ahora) if aplica else None
        if (
            aplica
            and link is None
            and generar_faltantes
            and parada_admite_seguimiento(sesion, parada, ruta, ahora)
        ):
            link = link_de_seguimiento(sesion, parada.id, ahora).link
        pedidos.append(
            PedidoKommo(
                parada.id,
                pedido.comprobante,
                pedido.nombre,
                telefonos[pedido.id],
                url_seguimiento(base_publica, link.token) if link else None,
                calcular_franja(parada.hora_aprox).texto,
                repeticiones[telefonos[pedido.id]] > 1,
                parada.tipo_cliente,
            )
        )
    if generar_faltantes:
        sesion.commit()
    else:
        sesion.rollback()
    return pedidos


def _cliente_kommo(token: str) -> httpx.Client:
    return httpx.Client(
        base_url=BASE_KOMMO,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/hal+json"},
        timeout=5,
    )


def _firma(
    secreto: str,
    token_sesion: str,
    ruta_id: int,
    vence: int,
    filas: list[FilaKommo],
) -> str:
    datos = json.dumps([token_sesion, ruta_id, vence, [asdict(f) for f in filas]], sort_keys=True)
    return hmac.digest(secreto.encode(), b"kommo-vista-previa\0" + datos.encode(), "sha256").hex()


def _operar(
    ruta_id: int,
    sesion: Session,
    ahora: datetime,
    token_sesion: str,
    confirmacion: Confirmacion | None = None,
) -> dict:
    config = get_settings()
    token = config.kommo_access_token.get_secret_value().strip()
    if not token:
        raise HTTPException(503, "Kommo no está configurado en este servidor.")
    if confirmacion and not 0 < confirmacion.vence - time() <= _VIGENCIA_PREVIA:
        raise HTTPException(409, "La vista previa venció. Volvé a abrirla.")
    if not _en_curso.acquire(blocking=False):
        raise HTTPException(409, "Hay otra operación con Kommo en curso. Probá cuando termine.")
    try:
        inicio = monotonic()
        with _cliente_kommo(token) as cliente:
            kommo = Kommo(cliente)
            pedidos = _pedidos(
                sesion, ruta_id, ahora, config.base_publica, generar_faltantes=confirmacion is None
            )
            filas = preparar(kommo, pedidos)
            vigentes = ahora + timedelta(seconds=monotonic() - inicio)
            if pedidos != _pedidos(sesion, ruta_id, vigentes, config.base_publica):
                raise HTTPException(409, _CAMBIO)
            listas = [f for f in filas if f.estado == "listo"]
            previa = None
            if confirmacion:
                firma = _firma(token, token_sesion, ruta_id, confirmacion.vence, listas)
                if time() >= confirmacion.vence or not hmac.compare_digest(
                    firma, confirmacion.firma
                ):
                    raise HTTPException(409, _CAMBIO)
                resultados = {f.parada_id: f for f in kommo.actualizar(listas)}
                filas = [resultados.get(f.parada_id, f) for f in filas]
            elif listas:
                vence = int(time()) + _VIGENCIA_PREVIA
                previa = {
                    "vence": vence,
                    "firma": _firma(token, token_sesion, ruta_id, vence, listas),
                }
            verificado_en = ahora + timedelta(seconds=monotonic() - inicio)
            guardar_resultado_kommo(sesion, pedidos, filas, verificado_en, token)
    except ErrorKommo as error:
        raise HTTPException(502, str(error)) from None
    finally:
        _en_curso.release()

    publicas = []
    for fila in filas:
        datos = asdict(fila)
        del datos["valores_anteriores"]
        publicas.append(datos)
    return {"filas": publicas, "confirmacion": previa}


@router.post("/vista-previa")
def vista_previa(
    ruta_id: int, sesion: SesionDep, ahora: RelojDep, token: TokenDep, response: Response
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return _operar(ruta_id, sesion, ahora, token or "")


@router.post("/confirmar")
def confirmar(
    ruta_id: int,
    sesion: SesionDep,
    ahora: RelojDep,
    token: TokenDep,
    response: Response,
    confirmacion: Confirmacion,
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return _operar(ruta_id, sesion, ahora, token or "", confirmacion)
