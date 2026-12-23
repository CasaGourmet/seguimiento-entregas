"""Guarda y presenta la última comprobación del campo de seguimiento en Kommo."""

import hmac
import json
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import EstadoParada
from seguimiento.dominio.tipo_cliente import GrupoAviso, grupo_de
from seguimiento.infra.kommo import BASE_KOMMO, FilaKommo, PedidoKommo
from seguimiento.infra.modelos import Parada


@dataclass(frozen=True)
class EstadoKommo:
    estado: str
    verificado_en: datetime | None = None
    url_lead: str | None = None


def identidad_kommo(
    secreto: str, telefono: str | None, comprobante: str, telefono_repetido: bool
) -> str | None:
    if not telefono:
        return None
    datos = json.dumps([telefono, comprobante, telefono_repetido]).encode()
    return hmac.digest(secreto.encode(), b"kommo-identidad\0" + datos, "sha256").hex()


def _huella(identidad: str | None, lead_id: int | None, valor: str | None) -> str | None:
    if identidad is None or lead_id is None or valor is None:
        return None
    return sha256(json.dumps([identidad, lead_id, valor]).encode()).hexdigest()


def guardar_resultado_kommo(
    sesion: Session,
    pedidos: list[PedidoKommo],
    filas: list[FilaKommo],
    ahora: datetime,
    secreto: str,
) -> None:
    """Guarda el lead identificado y, solo si Kommo confirmó el valor, la verificación."""
    if not filas:
        return
    # No consultar ni sobrescribir verificaciones históricas de clientes excluidos.
    por_parada = {
        fila.parada_id: fila for fila in filas if fila.estado not in ("no_aplica", "sin_clasificar")
    }
    if not por_parada:
        return
    por_pedido = {pedido.parada_id: pedido for pedido in pedidos}
    paradas = sesion.scalars(select(Parada).where(Parada.id.in_(por_parada)))
    for parada in paradas:
        fila = por_parada[parada.id]
        pedido = por_pedido[parada.id]
        parada.kommo_lead_id = fila.lead_id if fila.estado != "omitido" else None
        parada.kommo_identidad = (
            identidad_kommo(secreto, pedido.telefono, pedido.comprobante, pedido.telefono_repetido)
            if parada.kommo_lead_id is not None
            else None
        )
        huella = _huella(parada.kommo_identidad, parada.kommo_lead_id, fila.valor)
        if fila.estado in ("actualizado", "sin_cambios") and huella is not None:
            parada.kommo_huella_verificada = huella
            parada.kommo_verificado_en = ahora
            parada.kommo_no_sincronizado = False
        else:
            anterior = fila.valores_anteriores[0] if len(fila.valores_anteriores) == 1 else None
            observado = _huella(parada.kommo_identidad, parada.kommo_lead_id, anterior)
            # Conserva la prueba anterior solo mientras Kommo siga devolviendo aquel valor.
            parada.kommo_no_sincronizado = fila.estado in ("omitido", "sin_confirmar") or (
                parada.kommo_huella_verificada is not None
                and observado != parada.kommo_huella_verificada
            )
    sesion.commit()


def estado_kommo(
    parada: Parada, telefono: str | None, identidad: str | None, valor: str | None
) -> EstadoKommo:
    if grupo_de(parada.tipo_cliente) is not GrupoAviso.AUTOMATICO:
        estado = "SIN_CLASIFICAR" if parada.tipo_cliente is None else "NO_APLICA"
        return EstadoKommo(estado, parada.kommo_verificado_en)
    lead_id = parada.kommo_lead_id if identidad == parada.kommo_identidad else None
    puede_identificar = telefono is not None and parada.estado is not EstadoParada.QUITADA
    url_lead = f"{BASE_KOMMO}/leads/detail/{lead_id}" if puede_identificar and lead_id else None
    if parada.kommo_no_sincronizado or not puede_identificar:
        estado = "NO_SINCRONIZADO"
    elif parada.kommo_verificado_en is None:
        estado = "PENDIENTE"
    elif _huella(identidad, lead_id, valor) != parada.kommo_huella_verificada:
        estado = "RESINCRONIZAR"
    else:
        estado = "VERIFICADO"
    return EstadoKommo(estado, parada.kommo_verificado_en, url_lead)
