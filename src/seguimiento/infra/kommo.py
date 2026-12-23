"""Cliente de Kommo y conciliación de pedidos con leads."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from itertools import batched
from time import monotonic, sleep
from typing import Any

import httpx

from seguimiento.dominio.telefono import normalizar_telefono
from seguimiento.dominio.tipo_cliente import GrupoAviso, TipoCliente, grupo_de

BASE_KOMMO = "https://casagourmetonline.kommo.com"
CAMPO_SEGUIMIENTO = 1162856
_COMPROBANTE = re.compile(r"(?<![\w-])[A-Z]{0,3}\d{4,5}-\d{6,8}(?![\w-])")
_FRANJA_GUARDADA = re.compile(r"(?:durante el día|entre las \d{2}:\d{2} y las \d{2}:\d{2})")


class ErrorKommo(Exception):
    pass


class Kommo:
    def __init__(self, cliente: httpx.Client) -> None:
        self.cliente = cliente
        self._proxima_peticion = 0.0
        self._limite = monotonic() + 100

    def _pedir(self, metodo: str, recurso: str, **opciones: Any) -> dict:
        if monotonic() >= self._limite:
            raise ErrorKommo("La consulta demoró demasiado. Volvé a abrir la vista previa.")
        sleep(max(0, self._proxima_peticion - monotonic()))
        self._proxima_peticion = monotonic() + 0.2  # 5 req/s; Kommo admite hasta 7.
        try:
            respuesta = self.cliente.request(metodo, f"/api/v4/{recurso}", **opciones)
            respuesta.raise_for_status()
            datos = {} if respuesta.status_code == 204 else respuesta.json()
            if not isinstance(datos, dict):
                raise ValueError
            return datos
        except httpx.HTTPStatusError as error:
            raise ErrorKommo(f"Kommo respondió con HTTP {error.response.status_code}.") from None
        except (httpx.RequestError, ValueError):
            raise ErrorKommo("Kommo no respondió correctamente.") from None

    def _listar(self, recurso: str, parametros: list[tuple[str, Any]]) -> list[dict]:
        filas = []
        for pagina in range(1, 11):
            datos = self._pedir(
                "GET", recurso, params=[*parametros, ("limit", 250), ("page", pagina)]
            )
            filas.extend(_entidades(datos, recurso))
            if not (datos.get("_links") or {}).get("next"):
                return filas
        raise ErrorKommo("Kommo devolvió demasiadas coincidencias para verificar.")

    def contactos_por_telefono(self, telefono: str) -> list[dict]:
        contactos = self._listar("contacts", [("query", telefono), ("with", "leads")])
        return list(
            {
                c["id"]: c
                for c in contactos
                if not c.get("is_deleted") and telefono in _telefonos(c)
            }.values()
        )

    def leads_por_id(self, ids: set[int]) -> dict[int, dict]:
        return {
            lead["id"]: lead
            for lote in batched(sorted(ids), 100)
            for lead in self._listar(
                "leads", [("with", "contacts"), *(("filter[id][]", id_) for id_ in lote)]
            )
            if lead["id"] in lote
        }

    def actualizar(self, filas: list[FilaKommo]) -> list[FilaKommo]:
        """Envía solo el campo de seguimiento y verifica el valor con una lectura posterior."""
        resultados = []
        for lote in batched(filas, 25):
            try:
                self._pedir(
                    "PATCH",
                    "leads",
                    json=[
                        {
                            "id": fila.lead_id,
                            "custom_fields_values": [
                                {"field_id": CAMPO_SEGUIMIENTO, "values": [{"value": fila.valor}]}
                            ],
                        }
                        for fila in lote
                    ],
                )
                leidos = self.leads_por_id({fila.lead_id for fila in lote})
            except ErrorKommo as error:
                resultados.extend(
                    replace(f, estado="sin_confirmar", detalle=str(error)) for f in lote
                )
                resultados.extend(
                    replace(f, estado="pendiente", detalle="El lote anterior quedó sin confirmar.")
                    for f in filas[len(resultados) :]
                )
                return resultados
            for fila in lote:
                coincide = _valores_guardados(leidos.get(fila.lead_id, {})) == (fila.valor,)
                resultados.append(
                    replace(
                        fila,
                        estado="actualizado" if coincide else "sin_confirmar",
                        detalle="Link verificado en Kommo."
                        if coincide
                        else "Kommo no devolvió el link esperado.",
                    )
                )
        return resultados


def _entidades(datos: dict, recurso: str) -> list[dict]:
    return (datos.get("_embedded") or {}).get(recurso) or []


def _telefonos(contacto: dict) -> set[str | None]:
    return {
        normalizar_telefono(valor["value"])
        for campo in contacto.get("custom_fields_values") or []
        if campo.get("field_code") == "PHONE"
        for valor in campo.get("values") or []
        if isinstance(valor.get("value"), str)
    }


def _valores_guardados(lead: dict) -> tuple[str, ...]:
    return tuple(
        valor["value"]
        for campo in lead.get("custom_fields_values") or []
        if campo.get("field_id") == CAMPO_SEGUIMIENTO
        for valor in campo.get("values") or []
        if valor.get("value")
    )


@dataclass(frozen=True)
class PedidoKommo:
    parada_id: int
    comprobante: str
    cliente: str | None
    telefono: str | None
    url: str | None
    franja: str
    telefono_repetido: bool = False
    tipo_cliente: TipoCliente | None = None


@dataclass(frozen=True)
class FilaKommo:
    parada_id: int
    comprobante: str
    cliente: str | None
    url: str | None
    valor: str | None
    estado: str = "omitido"
    detalle: str = ""
    lead_id: int | None = None
    lead_nombre: str | None = None
    valores_anteriores: tuple[str, ...] = ()


def preparar(kommo: Kommo, pedidos: list[PedidoKommo]) -> list[FilaKommo]:
    contactos = {
        telefono: kommo.contactos_por_telefono(telefono)
        for telefono in dict.fromkeys(
            p.telefono
            for p in pedidos
            if grupo_de(p.tipo_cliente) is GrupoAviso.AUTOMATICO and p.url and p.telefono
        )
    }
    por_contacto = {
        c[0]["id"]: {lead["id"] for lead in _entidades(c[0], "leads")}
        for c in contactos.values()
        if len(c) == 1
    }
    leads = kommo.leads_por_id(set().union(*por_contacto.values()))
    filas = [_resolver(p, contactos.get(p.telefono, []), por_contacto, leads) for p in pedidos]
    usos = Counter(fila.lead_id for fila in filas if fila.lead_id is not None)
    return [
        replace(
            f, estado="omitido", detalle="El mismo lead coincide con varias paradas de la ruta."
        )
        if usos[f.lead_id] > 1
        else f
        for f in filas
    ]


def _resolver(
    pedido: PedidoKommo, contactos: list[dict], por_contacto: dict[int, set[int]], leads: dict
) -> FilaKommo:
    if grupo_de(pedido.tipo_cliente) is not GrupoAviso.AUTOMATICO:
        sin_tipo = pedido.tipo_cliente is None
        return FilaKommo(
            pedido.parada_id,
            pedido.comprobante,
            pedido.cliente,
            None,
            None,
            estado="sin_clasificar" if sin_tipo else "no_aplica",
            detalle="Sin clasificar: corregir el Tipo en la hoja." if sin_tipo else "",
        )
    valor = valor_para_kommo(pedido.url, pedido.franja)
    fila = FilaKommo(pedido.parada_id, pedido.comprobante, pedido.cliente, pedido.url, valor)
    if not pedido.url:
        return replace(fila, detalle="Sin link vigente para esta parada.")
    if not pedido.telefono:
        return replace(fila, detalle="Sin teléfono válido.")
    if not contactos:
        return replace(fila, detalle="No se encontró un contacto con ese teléfono.")
    if len(contactos) > 1:
        return replace(fila, detalle="Teléfono ambiguo: coincide con varios contactos de Kommo.")

    contacto_id = contactos[0]["id"]
    ids = por_contacto[contacto_id]
    if ids - leads.keys():
        return replace(fila, detalle="No se pudieron verificar todos los leads del contacto.")
    candidatos = [leads[id_] for id_ in ids if not leads[id_].get("is_deleted")]
    if not candidatos:
        return replace(fila, detalle="El contacto no tiene leads vinculados.")
    exactos = [lead for lead in candidatos if _coincide_comprobante(pedido, lead)]
    abiertos = [
        lead
        for lead in candidatos
        if isinstance(lead.get("status_id"), int)
        and lead["status_id"] not in (142, 143)
        and not lead.get("closed_at")
    ]
    if len(exactos) == 1:
        elegido = exactos[0]
    elif not exactos and len(candidatos) == len(abiertos) == 1 and not pedido.telefono_repetido:
        elegido = abiertos[0]
    else:
        return replace(
            fila, detalle="Lead ambiguo o sin verificar: revisá el comprobante en Kommo."
        )

    comprobantes = set(_COMPROBANTE.findall((elegido.get("name") or "").upper()))
    if comprobantes - {pedido.comprobante.strip().upper()}:
        return replace(fila, detalle="El título del lead menciona otro comprobante.")

    vinculados = {c["id"] for c in _entidades(elegido, "contacts")}
    if contacto_id not in vinculados or (len(vinculados) > 1 and not exactos):
        return replace(fila, detalle="No se pudo confirmar el contacto del lead.")
    if not isinstance(elegido.get("status_id"), int):
        return replace(fila, detalle="No se pudo verificar el estado del lead.")
    if elegido["status_id"] == 143:
        return replace(fila, detalle="El lead del comprobante está cerrado como perdido.")
    anteriores = _valores_guardados(elegido)
    fila = replace(
        fila, lead_id=elegido["id"], lead_nombre=elegido.get("name"), valores_anteriores=anteriores
    )
    if anteriores == (valor,):
        return replace(fila, estado="sin_cambios", detalle="Ya tiene este link y esta franja.")
    if len(anteriores) == 1 and _mismo_link(anteriores[0], pedido.url):
        return replace(fila, estado="listo", detalle="Actualiza la franja del mismo link.")
    if anteriores and not exactos:
        return replace(fila, detalle="El lead ya tiene otro link y falta confirmar el comprobante.")
    return replace(
        fila, estado="listo", detalle="Reemplaza el link anterior." if anteriores else ""
    )


def _mismo_link(valor: str, url: str) -> bool:
    if not isinstance(valor, str):
        return False
    partes = valor.split(maxsplit=1)
    return partes == [url] or (
        len(partes) == 2 and partes[0] == url and _FRANJA_GUARDADA.fullmatch(partes[1]) is not None
    )


def valor_para_kommo(url: str | None, franja: str) -> str | None:
    return f"{url} {franja}" if url else None


def _coincide_comprobante(pedido: PedidoKommo, lead: dict) -> bool:
    """Compara el comprobante completo, sin inferirlo de números parciales."""
    comprobante = pedido.comprobante.strip().upper()
    if not comprobante or not any(c.isdigit() for c in comprobante):
        return False
    nombre = (lead.get("name") or "").upper()
    if nombre.strip() == comprobante:
        return True
    return "-" in comprobante and bool(
        re.search(rf"(?<![\w-]){re.escape(comprobante)}(?![\w-])", nombre)
    )
