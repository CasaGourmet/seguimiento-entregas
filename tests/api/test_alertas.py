"""HU-16 y HU-12b con login, link del repartidor y Postgres reales."""

import re
from collections.abc import Iterator
from datetime import UTC, datetime
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import reloj
from seguimiento.api.limite import limitador_publico
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import EstadoParada, OrigenEvento
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Evento, Pedido, Ruta
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_links import crear_link_repartidor
from seguimiento.infra.servicio_recorrido import alta_parada, salir_ruta

pytestmark = pytest.mark.integracion
AHORA = datetime(2026, 11, 30, 14, tzinfo=UTC)
ALERTAS = "/api/panel/alertas"


@pytest.fixture
def escenario(engine: Engine) -> Iterator[tuple[TestClient, int, str]]:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    clave = token_urlsafe(20)
    with Session(engine) as s:
        crear_usuario(s, "operador_ficticio", clave)
        ruta = Ruta(fecha=AHORA.date(), repartidor="Repartidor Ficticio")
        pedido = Pedido(comprobante="FB9999-00001000", nombre="Cliente Ficticio")
        s.add_all([ruta, pedido])
        s.flush()
        parada_id = alta_parada(s, ruta.id, pedido.id, 1, AHORA).id
        salir_ruta(s, ruta.id, OrigenEvento.PANEL, AHORA)
        token = crear_link_repartidor(s, ruta.id, AHORA).link.token
        s.commit()

    limitador_publico.reiniciar()
    app.dependency_overrides.update(
        {get_session: sesion, ahora: lambda: AHORA, reloj: lambda: AHORA}
    )
    try:
        with TestClient(app, base_url="https://testserver", follow_redirects=False) as cliente:
            formulario = cliente.get("/login")
            csrf = re.search(r'name="csrf" value="([^"]+)"', formulario.text)
            assert csrf is not None
            login = cliente.post(
                "/login", data={"usuario": "operador_ficticio", "clave": clave, "csrf": csrf[1]}
            )
            assert login.status_code == 303
            panel = cliente.get("/")
            csrf = re.search(r'name="csrf-token" content="([^"]+)"', panel.text)
            assert csrf is not None
            cliente.headers["X-CSRF-Token"] = csrf[1]
            yield cliente, parada_id, token
    finally:
        app.dependency_overrides.clear()
        limitador_publico.reiniciar()


@pytest.mark.parametrize(
    ("accion", "destino", "fecha"),
    [("REPROGRAMAR", "A_REPROGRAMAR", "2026-12-01"), ("VUELVE", "DEVUELTO", None)],
)
def test_resolver_no_entrega_conserva_estado_y_registra_usuario(
    escenario: tuple[TestClient, int, str],
    engine: Engine,
    accion: str,
    destino: str,
    fecha: str | None,
) -> None:
    cliente, parada_id, token = escenario
    resultado = cliente.post(
        f"/api/repartidor/{token}/paradas/{parada_id}/estado",
        json={"estado": "NO_ENTREGADA", "motivo": "OTRO", "nota": "Entrada bloqueada"},
    )
    assert resultado.status_code == 200
    pendientes = cliente.get(ALERTAS).json()
    assert pendientes["total"] == 1
    alerta = pendientes["no_entregados"][0]
    assert (alerta["parada_id"], alerta["nota"]) == (parada_id, "Entrada bloqueada")

    url = f"{ALERTAS}/no-entregados/{alerta['id']}/resolver"
    cuerpo = {"accion": accion, "fecha_prevista": fecha}
    assert cliente.post(url, json=cuerpo).status_code == 204
    assert cliente.post(url, json=cuerpo).status_code == 409
    assert cliente.get(ALERTAS).json()["total"] == 0

    with Session(engine) as s:
        assert s.scalars(select(Pedido.resolucion)).one().value == destino
        evento = s.scalars(select(Evento).order_by(Evento.id.desc()).limit(1)).one()
        assert evento.estado_nuevo is evento.estado_anterior is EstadoParada.NO_ENTREGADA
        assert evento.origen is OrigenEvento.PANEL and evento.usuario_id is not None
        assert evento.datos.get("fecha_prevista") == fecha
        assert "Entrada bloqueada" not in str(evento.datos)


def test_correccion_del_panel_y_una_nueva_no_entrega(
    escenario: tuple[TestClient, int, str],
) -> None:
    cliente, parada_id, _ = escenario
    url = f"/api/panel/paradas/{parada_id}/estado"
    assert cliente.post(url, json={"estado": "ENTREGADA", "origen": "PANEL"}).status_code == 200
    sin_motivo = {"estado": "NO_ENTREGADA", "origen": "PANEL"}
    assert cliente.post(url, json=sin_motivo).status_code == 422
    assert cliente.post(url, json={**sin_motivo, "motivo": "RECHAZO"}).status_code == 200
    previa = cliente.get(ALERTAS).json()["no_entregados"][0]["id"]
    assert cliente.post(url, json={"estado": "EN_CAMINO", "origen": "PANEL"}).status_code == 200
    assert cliente.get(ALERTAS).json()["total"] == 0
    assert cliente.post(url, json={**sin_motivo, "motivo": "RECHAZO"}).status_code == 200
    assert cliente.get(ALERTAS).json()["no_entregados"][0]["id"] != previa
    assert (
        cliente.post(
            f"{ALERTAS}/no-entregados/{previa}/resolver", json={"accion": "VUELVE"}
        ).status_code
        == 409
    )


def test_conflicto_reintentado_se_registra_una_vez_y_se_puede_revisar(
    escenario: tuple[TestClient, int, str],
    engine: Engine,
) -> None:
    cliente, parada_id, token = escenario
    panel = f"/api/panel/paradas/{parada_id}/estado"
    assert cliente.post(panel, json={"estado": "ENTREGADA", "origen": "PANEL"}).status_code == 200
    movil = f"/api/repartidor/{token}/paradas/{parada_id}/estado"
    accion = {"estado": "NO_ENTREGADA", "motivo": "RECHAZO", "id_accion": str(uuid4())}
    for _ in range(2):
        assert cliente.post(movil, json=accion).status_code == 409
    alertas = cliente.get(ALERTAS).json()
    assert alertas["total"] == 1
    conflicto = alertas["conflictos"][0]
    assert (conflicto["parada_id"], conflicto["accion"]) == (parada_id, "NO_ENTREGADA")

    revisar = f"{ALERTAS}/conflictos/{conflicto['id']}/revisar"
    assert cliente.post(revisar, headers={"X-CSRF-Token": ""}).status_code == 403
    for _ in range(2):
        assert cliente.post(revisar).status_code == 204
    assert cliente.get(ALERTAS).json()["total"] == 0
    detalle = cliente.get(f"/api/panel/busqueda/paradas/{parada_id}").json()
    assert [e["detalle"] for e in detalle["historial"][-2:]] == [
        "Conflicto de sincronización: No entregado",
        "Conflicto revisado",
    ]

    assert cliente.post(panel, json={"estado": "EN_CAMINO", "origen": "PANEL"}).status_code == 200
    assert cliente.post(movil, json=accion).status_code == 409
    assert cliente.get(ALERTAS).json()["total"] == 0
    with Session(engine) as s:
        original = s.get_one(Evento, conflicto["id"])
        assert original.estado_anterior is original.estado_nuevo is EstadoParada.ENTREGADA


def test_alertas_protegidas_y_contador_en_el_panel(escenario: tuple[TestClient, int, str]) -> None:
    cliente, _, _ = escenario
    for ruta in ("/", "/tablero", "/importar", "/buscar", "/alertas"):
        pagina = cliente.get(ruta)
        assert pagina.status_code == 200
        assert 'id="contador-alertas"' in pagina.text
    cliente.cookies.clear()
    assert cliente.get(ALERTAS).status_code == 401
    assert cliente.get("/alertas").headers["location"] == "/login"


def test_corregir_desde_un_detalle_desactualizado_no_pisa_la_parada(
    escenario: tuple[TestClient, int, str],
) -> None:
    cliente, parada_id, _ = escenario
    url = f"/api/panel/paradas/{parada_id}/estado"
    assert cliente.post(url, json={"estado": "ENTREGADA", "origen": "PANEL"}).status_code == 200
    r = cliente.post(
        url,
        json={
            "estado": "NO_ENTREGADA",
            "origen": "PANEL",
            "motivo": "RECHAZO",
            "estado_esperado": "LLEGANDO",
        },
    )
    assert r.status_code == 409
    assert cliente.get(ALERTAS).json()["total"] == 0
