"""Sincronización manual con Kommo simulado; jamás se llama a la cuenta real."""

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.api import acceso
from seguimiento.api import kommo as api
from seguimiento.api.main import app
from seguimiento.dominio.entidades import EstadoParada, TipoLink
from seguimiento.dominio.tipo_cliente import TipoCliente
from seguimiento.infra import kommo as integracion
from seguimiento.infra.config import Settings, get_settings
from seguimiento.infra.db import get_session
from seguimiento.infra.kommo import CAMPO_SEGUIMIENTO, PedidoKommo
from seguimiento.infra.modelos import LinkAcceso, Parada, Pedido, Ruta

RUTA = "/api/panel/tablero/rutas/1/kommo"
HOY = datetime(2026, 12, 23, 15, tzinfo=UTC)
BASE = "https://seguimiento.ejemplo.test"
LLAMADAS = 120


def pedido(n=1, telefono=None, franja="entre las 11:30 y las 13:30", **datos):
    datos.setdefault("tipo_cliente", TipoCliente.PARTICULAR)
    return PedidoKommo(
        n,
        f"FA9999-{n:08}",
        f"Cliente de prueba {n}",
        telefono or f"115550{n:04}",
        f"{BASE}/s/link-ficticio-{n:08}",
        franja,
        **datos,
    )


class KommoFicticio:
    def __init__(self):
        self.contactos = {}
        self.leads = {}
        self.escrituras = []
        self.error_en_lote = None
        self.segunda_pagina = {}
        self.consultas = []

    def agregar(self, p, *, contacto_id=None, lead_id=None, **campos):
        cid = contacto_id or p.parada_id
        lid = lead_id or p.parada_id + 1000
        contacto = {
            "id": cid,
            "custom_fields_values": [
                {
                    "field_code": "PHONE",
                    "values": [{"value": f"+54 9 ({p.telefono[:2]}) {p.telefono[2:]}"}],
                }
            ],
            "_embedded": {"leads": [{"id": lid}]},
        }
        self.contactos.setdefault(p.telefono, []).append(contacto)
        self.leads[lid] = {
            "id": lid,
            "name": p.comprobante,
            "status_id": 900,
            "_embedded": {"contacts": [{"id": cid}]},
            **campos,
        }
        return self.leads[lid]

    def responder(self, req):
        assert req.headers["Authorization"] == "Bearer token-ficticio"
        assert req.url.host == "casagourmetonline.kommo.com"
        clave = req.method, req.url.path
        self.consultas.append(clave)
        if clave == ("GET", "/api/v4/contacts"):
            telefono = req.url.params["query"]
            if req.url.params["page"] == "2":
                return httpx.Response(
                    200,
                    json={
                        "_embedded": {
                            "contacts": self.segunda_pagina[telefono],
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "_embedded": {"contacts": self.contactos.get(telefono, [])},
                    "_links": {"next": {"href": "/api/v4/contacts?page=2"}}
                    if telefono in self.segunda_pagina
                    else {},
                },
            )
        if clave == ("GET", "/api/v4/leads"):
            assert req.url.params["with"] == "contacts"
            ids = map(int, req.url.params.get_list("filter[id][]"))
            return httpx.Response(
                200,
                json={
                    "_embedded": {
                        "leads": [self.leads[id_] for id_ in ids if id_ in self.leads],
                    }
                },
            )
        assert clave == ("PATCH", "/api/v4/leads")
        cambios = json.loads(req.content)
        self.escrituras.append(cambios)
        if self.error_en_lote == len(self.escrituras):
            return httpx.Response(429)
        for cambio in cambios:
            assert set(cambio) == {"id", "custom_fields_values"}
            (campo,) = cambio["custom_fields_values"]
            assert set(campo) == {"field_id", "values"}
            assert campo["field_id"] == CAMPO_SEGUIMIENTO
            anterior = self.leads[cambio["id"]].get("custom_fields_values", [])
            self.leads[cambio["id"]]["custom_fields_values"] = [
                c for c in anterior if c["field_id"] != CAMPO_SEGUIMIENTO
            ] + [campo]
        return httpx.Response(200, json={"_embedded": {"leads": cambios}})


@pytest.fixture
def simulado(monkeypatch, request):
    kommo = KommoFicticio()
    monkeypatch.setenv("BASE_PUBLICA", BASE)
    monkeypatch.setenv("KOMMO_ACCESS_TOKEN", "token-ficticio")
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)
    if request.node.get_closest_marker("integracion") is None:
        monkeypatch.setattr(api, "guardar_resultado_kommo", lambda *_: None)
    monkeypatch.setattr(integracion, "sleep", lambda _: None)
    monkeypatch.setattr(
        api,
        "get_settings",
        lambda: Settings(
            database_url="postgresql+psycopg://no-conectar/postgres",
            kommo_access_token="token-ficticio",
            base_publica=BASE,
        ),
    )
    monkeypatch.setattr(
        api,
        "_cliente_kommo",
        lambda token: httpx.Client(
            base_url=integracion.BASE_KOMMO,
            transport=httpx.MockTransport(kommo.responder),
            headers={"Authorization": f"Bearer {token}"},
        ),
    )
    return kommo


@pytest.fixture
def panel(monkeypatch) -> Iterator[TestClient]:
    def sesion_ficticia(_sesion, token, _ahora):
        if token in ("sesion-de-prueba", "otra-sesion"):
            return SimpleNamespace(id=1), SimpleNamespace(csrf="csrf-de-prueba")
        return None

    monkeypatch.setattr(acceso, "_sesion_de", sesion_ficticia)
    app.dependency_overrides[get_session] = lambda: None
    app.dependency_overrides[acceso.reloj] = lambda: HOY
    try:
        with TestClient(app, headers={"X-CSRF-Token": "csrf-de-prueba"}) as cliente:
            cliente.cookies.set("sesion", "sesion-de-prueba")
            yield cliente
    finally:
        app.dependency_overrides.clear()


def _previa(panel, ruta=RUTA):
    resp = panel.post(ruta + "/vista-previa")
    assert resp.status_code == 200, resp.text
    assert resp.headers["Cache-Control"] == "no-store"
    return resp.json()


def test_120_pedidos_reutilizan_el_link_y_solo_escriben_el_campo_confirmado(
    panel, simulado, monkeypatch
):
    pedidos = [pedido(n) for n in range(1, LLAMADAS + 1)]
    monkeypatch.setattr(api, "_pedidos", lambda *_, **__: pedidos)
    ajeno = {"field_id": 321, "values": [{"value": "dato ficticio"}]}
    for p in pedidos:
        simulado.agregar(p, custom_fields_values=[ajeno])
    previa = _previa(panel)
    assert len(previa["filas"]) == LLAMADAS
    assert all(f["estado"] == "listo" for f in previa["filas"])
    assert [f["url"] for f in previa["filas"]] == [p.url for p in pedidos]
    assert simulado.escrituras == []
    resp = panel.post(RUTA + "/confirmar", json=previa["confirmacion"])
    assert resp.status_code == 200, resp.text
    assert all(f["estado"] == "actualizado" for f in resp.json()["filas"])
    assert [len(lote) for lote in simulado.escrituras] == [25, 25, 25, 25, 20]
    for p in pedidos:
        assert simulado.leads[1000 + p.parada_id]["custom_fields_values"] == [
            ajeno,
            {"field_id": CAMPO_SEGUIMIENTO, "values": [{"value": f"{p.url} {p.franja}"}]},
        ]
    siguiente = _previa(panel)
    assert not siguiente["confirmacion"]
    assert all(f["estado"] == "sin_cambios" for f in siguiente["filas"])


@pytest.mark.parametrize("sufijo", ["", " durante el día", " entre las 09:30 y las 11:30"])
def test_actualiza_la_franja_del_mismo_link_sin_comprobante_en_el_lead(
    panel, simulado, monkeypatch, sufijo
):
    p = pedido()
    pedidos = [p]
    monkeypatch.setattr(api, "_pedidos", lambda *_, **__: pedidos)
    simulado.agregar(
        p,
        name="Lead abierto sin comprobante",
        custom_fields_values=[
            {"field_id": CAMPO_SEGUIMIENTO, "values": [{"value": p.url + sufijo}]}
        ],
    )
    previa = _previa(panel)
    assert previa["filas"][0]["estado"] == "listo"
    assert previa["filas"][0]["valor"] == f"{p.url} entre las 11:30 y las 13:30"
    assert simulado.escrituras == []

    pedidos[0] = replace(p, franja="entre las 12:30 y las 14:30")
    assert panel.post(RUTA + "/confirmar", json=previa["confirmacion"]).status_code == 409
    assert simulado.escrituras == []
    nueva = _previa(panel)
    resp = panel.post(RUTA + "/confirmar", json=nueva["confirmacion"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["filas"][0]["estado"] == "actualizado"
    assert simulado.escrituras[0][0]["custom_fields_values"] == [
        {"field_id": CAMPO_SEGUIMIENTO, "values": [{"value": nueva["filas"][0]["valor"]}]}
    ]


def test_omite_ambiguos_y_distingue_comprobantes_del_mismo_contacto(panel, simulado, monkeypatch):
    uno, dos, tres, cuatro, cinco = [pedido(n) for n in range(1, 6)]
    p = pedido(6, telefono=uno.telefono, telefono_repetido=True)
    q = pedido(7, telefono=uno.telefono, telefono_repetido=True)
    sin_link = PedidoKommo(
        8,
        "FA9999-00000008",
        "Sin link",
        "1155500077",
        None,
        "durante el día",
        tipo_cliente=TipoCliente.PARTICULAR,
    )
    monkeypatch.setattr(
        api, "_pedidos", lambda *_, **__: [uno, dos, tres, cuatro, cinco, p, q, sin_link]
    )
    simulado.agregar(uno, name="Lead sin comprobante")
    lead_p = simulado.agregar(p, contacto_id=1, status_id=142)
    lead_q = simulado.agregar(q, contacto_id=1, name=f"Pedido {q.comprobante}")
    contactos = simulado.contactos[uno.telefono]
    contactos[0]["_embedded"]["leads"] += [{"id": lead_p["id"]}, {"id": lead_q["id"]}]
    simulado.contactos[uno.telefono] = contactos[:1]
    simulado.agregar(
        dos,
        custom_fields_values=[
            {"field_id": CAMPO_SEGUIMIENTO, "values": [{"value": dos.url}]},
        ],
    )
    simulado.agregar(dos, contacto_id=222, lead_id=2222)
    simulado.segunda_pagina[dos.telefono] = [simulado.contactos[dos.telefono].pop()]
    simulado.agregar(
        tres,
        name="Lead sin comprobante",
        custom_fields_values=[
            {
                "field_id": CAMPO_SEGUIMIENTO,
                "values": [{"value": f"{tres.url}-otro durante el día"}],
            },
        ],
    )
    simulado.agregar(cuatro, name=pedido(9).comprobante)
    contacto_parcial = simulado.contactos[cuatro.telefono][0]
    simulado.contactos[cinco.telefono] = [contacto_parcial]
    previa = _previa(panel)
    assert [f["estado"] for f in previa["filas"]] == [
        "omitido",
        "omitido",
        "omitido",
        "omitido",
        "omitido",
        "listo",
        "listo",
        "omitido",
    ]
    assert "varios contactos" in previa["filas"][1]["detalle"]
    assert "ya tiene otro link" in previa["filas"][2]["detalle"]
    assert "otro comprobante" in previa["filas"][3]["detalle"]
    assert "Sin link vigente" in previa["filas"][7]["detalle"]
    assert simulado.escrituras == []
    resp = panel.post(RUTA + "/confirmar", json=previa["confirmacion"])
    assert resp.status_code == 200, resp.text
    assert [c["id"] for c in simulado.escrituras[0]] == [1006, 1007]


def test_exige_sesion_csrf_y_previa_vigente_de_la_misma_ruta_y_sesion(panel, simulado, monkeypatch):
    p = pedido()
    simulado.agregar(p)
    monkeypatch.setattr(api, "_pedidos", lambda *_, **__: [p])
    previa = _previa(panel)["confirmacion"]
    assert panel.post(RUTA + "/confirmar").status_code == 422
    assert (
        panel.post(RUTA + "/confirmar", json=previa, headers={"X-CSRF-Token": ""}).status_code
        == 403
    )
    assert panel.post(RUTA.replace("/1/", "/2/") + "/confirmar", json=previa).status_code == 409
    panel.cookies.set("sesion", "otra-sesion")
    assert panel.post(RUTA + "/confirmar", json=previa).status_code == 409
    panel.cookies.clear()
    assert panel.post(RUTA + "/confirmar", json=previa).status_code == 401
    assert panel.post(RUTA + "/vista-previa").status_code == 401
    panel.cookies.set("sesion", "sesion-de-prueba")
    assert panel.post(RUTA + "/confirmar", json={**previa, "vence": 1}).status_code == 409
    simulado.leads[1001]["name"] = "Nombre cambiado"
    assert panel.post(RUTA + "/confirmar", json=previa).status_code == 409
    assert simulado.escrituras == []


def test_no_reintenta_escrituras_y_reporta_resultados_parciales(panel, simulado, monkeypatch):
    pedidos = [pedido(n) for n in range(1, 52)]
    monkeypatch.setattr(api, "_pedidos", lambda *_, **__: pedidos)
    for p in pedidos:
        simulado.agregar(p)
    previa = _previa(panel)
    simulado.error_en_lote = 2
    resp = panel.post(RUTA + "/confirmar", json=previa["confirmacion"])
    assert resp.status_code == 200, resp.text
    estados = [f["estado"] for f in resp.json()["filas"]]
    assert estados == ["actualizado"] * 25 + ["sin_confirmar"] * 25 + ["pendiente"]
    assert len(simulado.escrituras) == 2


@pytest.mark.integracion
def test_vista_previa_prepara_links_y_confirmar_solo_usa_links_vigentes(
    panel, simulado, engine: Engine
):
    def sesion():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = sesion
    p = pedido()
    p2 = pedido(2)
    simulado.agregar(p, name="Lead abierto sin comprobante")
    simulado.agregar(p2)
    with Session(engine) as s:
        ruta = Ruta(fecha=date(2026, 12, 23), repartidor="Ruta ficticia")
        otra = Ruta(fecha=ruta.fecha, repartidor="Otra ruta ficticia")
        anterior = Ruta(fecha=date(2026, 12, 22), repartidor="Ruta anterior ficticia")
        vencida = Ruta(fecha=date(2026, 12, 10), repartidor="Ruta vencida ficticia")
        s.add_all([ruta, otra, anterior, vencida])
        s.flush()
        ruta_id = ruta.id
        vencida_id = vencida.id
        token = "tokenExistenteDePrueba123"
        token_movido = "tokenReprogramadoDePrueba123"
        paradas = {}
        reprogramado = Pedido(comprobante=pedido(5).comprobante, telefono=None)
        s.add(reprogramado)
        for n, destino, estado in (
            (1, ruta, EstadoParada.PROGRAMADA),
            (2, ruta, EstadoParada.PROGRAMADA),
            (3, ruta, EstadoParada.QUITADA),
            (4, otra, EstadoParada.PROGRAMADA),
            (5, ruta, EstadoParada.PROGRAMADA),
            (6, anterior, EstadoParada.QUITADA),
            (7, vencida, EstadoParada.PROGRAMADA),
        ):
            telefono = {1: p.telefono, 2: p2.telefono, 4: p.telefono}.get(n)
            cliente = (
                reprogramado
                if n in (5, 6)
                else Pedido(comprobante=pedido(n).comprobante, telefono=telefono)
            )
            s.add(cliente)
            s.flush()
            parada = Parada(
                ruta_id=destino.id,
                pedido_id=cliente.id,
                orden=n,
                estado=estado,
                hora_aprox=time(12) if n == 2 else None,
                tipo_cliente=TipoCliente.PARTICULAR,
            )
            s.add(parada)
            s.flush()
            paradas[n] = parada.id
            if n in (1, 6):
                s.add(
                    LinkAcceso(
                        tipo=TipoLink.SEGUIMIENTO,
                        parada_id=parada.id,
                        token=token if n == 1 else token_movido,
                    )
                )
        s.commit()
    url_ruta = RUTA.replace("/1/", f"/{ruta_id}/")

    def tablero():
        resp = panel.get("/api/panel/tablero?fecha=2026-12-23")
        assert resp.status_code == 200, resp.text
        ruta_json = next(r for r in resp.json()["rutas"] if r["id"] == ruta_id)
        return {p["orden"]: p for p in ruta_json["paradas"]}

    sin_consultar = tablero()
    assert sin_consultar[2]["kommo"]["estado"] == "PENDIENTE"
    assert sin_consultar[2]["kommo"]["verificado_en"] is None
    assert sin_consultar[2]["kommo"]["url_lead"] is None
    assert simulado.consultas == []
    previa = _previa(panel, url_ruta)
    primera, segunda, reprogramada = previa["filas"]
    assert primera["url"] == f"{BASE}/s/{token}"
    assert primera["estado"] == "omitido"  # El mismo teléfono tiene un pedido en otra ruta.
    assert segunda["estado"] == "listo"
    assert segunda["url"].startswith(f"{BASE}/s/")
    assert segunda["valor"] == f"{segunda['url']} entre las 11:30 y las 13:30"
    assert reprogramada["url"] == f"{BASE}/s/{token_movido}"
    assert reprogramada["estado"] == "omitido"  # El link se prepara aunque falte el teléfono.
    despues_previa = tablero()
    assert despues_previa[1]["kommo"]["estado"] == "NO_SINCRONIZADO"
    assert despues_previa[1]["kommo"]["url_lead"] is None
    assert despues_previa[2]["kommo"]["estado"] == "PENDIENTE"
    assert despues_previa[2]["kommo"]["verificado_en"] is None
    assert despues_previa[2]["kommo"]["url_lead"] == f"{integracion.BASE_KOMMO}/leads/detail/1002"
    assert _previa(panel, url_ruta)["filas"] == previa["filas"]
    assert _previa(panel, RUTA.replace("/1/", f"/{vencida_id}/"))["filas"][0]["url"] is None
    assert simulado.escrituras == []
    with Session(engine) as s:
        links = {link.parada_id: link for link in s.scalars(select(LinkAcceso))}
        assert set(links) == {paradas[1], paradas[2], paradas[5]}
        assert segunda["url"] == f"{BASE}/s/{links[paradas[2]].token}"
        links[paradas[2]].revocado_en = HOY
        s.commit()
    assert panel.post(url_ruta + "/confirmar", json=previa["confirmacion"]).status_code == 409
    assert simulado.escrituras == []
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(LinkAcceso)) == 3

    nueva = _previa(panel, url_ruta)
    assert nueva["filas"][1]["url"] != segunda["url"]
    resp = panel.post(url_ruta + "/confirmar", json=nueva["confirmacion"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["filas"][1]["estado"] == "actualizado"
    assert len(simulado.escrituras) == 1
    assert simulado.escrituras[0][0]["custom_fields_values"][0]["values"] == [
        {"value": nueva["filas"][1]["valor"]},
    ]
    consultas = list(simulado.consultas)
    pedido_verificado = tablero()[2]
    assert pedido_verificado["kommo"]["estado"] == "VERIFICADO"
    assert pedido_verificado["kommo"]["verificado_en"] is not None
    assert pedido_verificado["kommo"]["verificado_texto"].startswith("23/12/2026")
    assert pedido_verificado["aviso"] != "ENVIADO"
    assert tablero()[2] == pedido_verificado
    assert simulado.consultas == consultas

    with Session(engine) as s:
        s.get_one(Parada, paradas[2]).hora_aprox = time(14)
        s.commit()
    cambio_hora = tablero()[2]["kommo"]
    assert cambio_hora["estado"] == "RESINCRONIZAR"
    assert cambio_hora["verificado_en"] == pedido_verificado["kommo"]["verificado_en"]
    assert cambio_hora["url_lead"] == pedido_verificado["kommo"]["url_lead"]

    # Reclasificar no debe destruir la última comprobación ni tocar Kommo.
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[2])
        parada.tipo_cliente = TipoCliente.MAYORISTA
        historial = (
            parada.kommo_lead_id,
            parada.kommo_identidad,
            parada.kommo_huella_verificada,
            parada.kommo_verificado_en,
            parada.kommo_no_sincronizado,
        )
        s.commit()
    assert tablero()[2]["kommo"]["estado"] == "NO_APLICA"
    assert _previa(panel, url_ruta)["filas"][1]["estado"] == "no_aplica"
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[2])
        assert (
            parada.kommo_lead_id,
            parada.kommo_identidad,
            parada.kommo_huella_verificada,
            parada.kommo_verificado_en,
            parada.kommo_no_sincronizado,
        ) == historial
        parada.tipo_cliente = TipoCliente.PARTICULAR
        s.commit()
    assert tablero()[2]["kommo"]["estado"] == "RESINCRONIZAR"

    # El valor exacto ya existe en Kommo y la vista previa puede verificarlo por lectura.
    campo = simulado.leads[1002]["custom_fields_values"][0]
    campo["values"] = [{"value": f"{nueva['filas'][1]['url']} entre las 13:30 y las 15:30"}]
    assert _previa(panel, url_ruta)["filas"][1]["estado"] == "sin_cambios"
    assert tablero()[2]["kommo"]["estado"] == "VERIFICADO"
    assert len(simulado.escrituras) == 1

    confirmado = campo["values"]
    campo["values"] = []
    assert _previa(panel, url_ruta)["filas"][1]["estado"] == "listo"
    assert tablero()[2]["kommo"]["estado"] == "NO_SINCRONIZADO"
    campo["values"] = confirmado
    assert _previa(panel, url_ruta)["filas"][1]["estado"] == "sin_cambios"

    with Session(engine) as s:
        links = s.scalars(select(LinkAcceso).where(LinkAcceso.parada_id == paradas[2]))
        for link in links:
            link.revocado_en = HOY
        s.commit()
    assert tablero()[2]["kommo"]["estado"] == "RESINCRONIZAR"

    simulado.agregar(p2, contacto_id=222, lead_id=2222)
    assert _previa(panel, url_ruta)["filas"][1]["estado"] == "omitido"
    ambiguo = tablero()[2]["kommo"]
    assert ambiguo["estado"] == "NO_SINCRONIZADO"
    assert ambiguo["verificado_en"] is not None
    assert ambiguo["url_lead"] is None
    assert len(simulado.escrituras) == 1


def test_kommo_solo_consulta_y_actualiza_particulares_y_consumidores(panel, simulado, monkeypatch):
    tipos = [
        TipoCliente.PARTICULAR,
        TipoCliente.CONSUMIDOR_FINAL,
        TipoCliente.MAYORISTA,
        TipoCliente.REVENDEDOR,
        None,
    ]
    pedidos = [pedido(n, tipo_cliente=t) for n, t in enumerate(tipos, 1)]
    monkeypatch.setattr(api, "_pedidos", lambda *_, **__: pedidos)
    for p in pedidos:
        simulado.agregar(p)
    previa = _previa(panel)
    assert [f["estado"] for f in previa["filas"]] == [
        "listo",
        "listo",
        "no_aplica",
        "no_aplica",
        "sin_clasificar",
    ]
    assert simulado.consultas.count(("GET", "/api/v4/contacts")) == 2
    resp = panel.post(RUTA + "/confirmar", json=previa["confirmacion"])
    assert resp.status_code == 200
    assert [f["id"] for lote in simulado.escrituras for f in lote] == [1001, 1002]


def test_kommo_sin_clientes_elegibles_no_hace_peticiones(panel, simulado, monkeypatch):
    pedidos = [
        pedido(n, tipo_cliente=t)
        for n, t in enumerate([TipoCliente.MAYORISTA, TipoCliente.REVENDEDOR, None], 1)
    ]
    monkeypatch.setattr(api, "_pedidos", lambda *_, **__: pedidos)
    previa = _previa(panel)
    assert previa["confirmacion"] is None
    assert simulado.consultas == []


def test_reclasificar_antes_de_confirmar_invalida_la_firma(panel, simulado, monkeypatch):
    pedidos = [pedido()]
    simulado.agregar(pedidos[0])
    monkeypatch.setattr(api, "_pedidos", lambda *_, **__: pedidos)
    previa = _previa(panel)
    pedidos[0] = replace(pedidos[0], tipo_cliente=TipoCliente.REVENDEDOR)
    assert panel.post(RUTA + "/confirmar", json=previa["confirmacion"]).status_code == 409
    assert simulado.escrituras == []
