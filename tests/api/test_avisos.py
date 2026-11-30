"""HU-13: avisos de "salió" desde el panel, con sesión y Postgres reales. Datos ficticios."""

import re
from collections.abc import Iterator
from datetime import UTC, date, datetime
from datetime import time as hora
from itertools import count
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import reloj
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import EstadoParada, OrigenEvento, TipoLink
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import LinkAcceso, Parada, Pedido, Ruta, Usuario
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_recorrido import alta_parada, cambiar_estado, salir_ruta

pytestmark = pytest.mark.integracion

FIXTURES = Path(__file__).parent.parent / "fixtures"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CLAVE = "clave-ficticia-1"
BASE = "https://seguimiento.ejemplo.test"
DIA = date(2026, 11, 19)
AHORA = datetime(2026, 11, 19, 12, 40, 0, tzinfo=UTC)  # 09:40 ART del 19/11
_NUMEROS = count(1)


@pytest.fixture
def cliente(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    monkeypatch.setenv("BASE_PUBLICA", BASE)
    from seguimiento.infra import config

    config.get_settings.cache_clear()
    with Session(engine) as s:
        crear_usuario(s, "maria", CLAVE)
        s.commit()
    app.dependency_overrides[get_session] = sesion
    app.dependency_overrides[reloj] = lambda: AHORA
    app.dependency_overrides[ahora] = lambda: AHORA
    yield TestClient(app, base_url="https://testserver", follow_redirects=False)
    app.dependency_overrides.clear()
    config.get_settings.cache_clear()


def entrar(cliente: TestClient) -> dict[str, str]:
    """Inicia sesión y devuelve la cabecera CSRF de la sesión."""
    pagina = cliente.get("/login")
    csrf = re.search(r'name="csrf" value="([^"]+)"', pagina.text).group(1)  # type: ignore[union-attr]
    r = cliente.post("/login", data={"usuario": "maria", "clave": CLAVE, "csrf": csrf})
    assert r.status_code == 303
    tablero = cliente.get("/tablero")
    token = re.search(r'name="csrf-token" content="([^"]+)"', tablero.text).group(1)  # type: ignore[union-attr]
    return {"X-CSRF-Token": token}


def crear_ruta(engine: Engine, clientes: list[dict[str, Any]], salir: bool = True) -> list[int]:
    """Ruta ficticia del 19/11; devuelve los ids de parada en orden."""
    with Session(engine) as s:
        ruta = Ruta(fecha=DIA, repartidor=f"Repartidor Ficticio {next(_NUMEROS)}")
        s.add(ruta)
        s.flush()
        ids = []
        for orden, datos in enumerate(clientes, start=1):
            pedido = Pedido(
                comprobante=f"FB0010-{next(_NUMEROS):08d}",
                nombre=datos.get("nombre", f"Particular Cliente Ficticio {orden}"),
                telefono=datos.get("telefono", f"11000000{orden:02d}"),
            )
            s.add(pedido)
            s.flush()
            parada = alta_parada(s, ruta.id, pedido.id, orden, AHORA)
            parada.hora_aprox = datos.get("hora")
            parada.localidad = "Ciudad Ficticia"
            parada.aviso_activo = datos.get("aviso", pedido.telefono is not None)
            ids.append(parada.id)
        if salir:
            salir_ruta(s, ruta.id, OrigenEvento.PANEL, AHORA)
        s.commit()
        return ids


def ruta_de(engine: Engine, parada_id: int) -> int:
    with Session(engine) as s:
        parada = s.get(Parada, parada_id)
        assert parada is not None
        return parada.ruta_id


def pendientes(cliente: TestClient, ruta_id: int) -> list[int]:
    r = cliente.get(f"/api/panel/avisos/rutas/{ruta_id}")
    assert r.status_code == 200, r.text
    return [p["parada_id"] for p in r.json()["pendientes"]]


def test_con_la_hoja_de_26_paradas_hay_24_avisos_pendientes(
    cliente: TestClient, engine: Engine
) -> None:
    """Criterio de aceptación de RF-23 con el fixture anonimizado (2 paradas sin teléfono)."""
    csrf = entrar(cliente)
    nombre = "valido_1_solapa_19-11.xlsx"
    archivo = {"archivo": (nombre, (FIXTURES / nombre).read_bytes(), XLSX)}
    assert cliente.post("/api/panel/importaciones", files=archivo, headers=csrf).status_code in (
        200,
        201,
    )
    with Session(engine) as s:
        ruta = s.scalars(select(Ruta)).one()
        ruta_id = ruta.id
    assert pendientes(cliente, ruta_id) == []  # la ruta todavía no salió
    assert (
        cliente.post(f"/api/panel/tablero/rutas/{ruta_id}/salida", headers=csrf).status_code == 204
    )

    r = cliente.get(f"/api/panel/avisos/rutas/{ruta_id}").json()
    assert r["total"] == 24
    ordenes = [p["orden"] for p in r["pendientes"]]
    assert ordenes == sorted(ordenes) and 8 not in ordenes and 22 not in ordenes
    tablero = cliente.get("/api/panel/tablero?fecha=2026-11-19").json()["rutas"][0]
    assert tablero["avisos_pendientes"] == 24


def test_enviar_arma_el_link_de_whatsapp_y_lo_registra(cliente: TestClient, engine: Engine) -> None:
    (parada_id,) = crear_ruta(
        engine,
        [{"telefono": "1100000000", "hora": hora(9, 55), "nombre": "Particular Juana Ficticia"}],
    )
    csrf = entrar(cliente)
    r = cliente.post(f"/api/panel/avisos/paradas/{parada_id}/enviar", headers=csrf)
    assert r.status_code == 200, r.text
    datos = r.json()
    partes = urlsplit(datos["url_whatsapp"])
    assert (partes.netloc, partes.path) == ("wa.me", "/5491100000000")
    texto = parse_qs(partes.query)["text"][0]
    assert texto == datos["texto"]
    assert texto.startswith("¡Hola Juana Ficticia! Tu pedido de Casa Gourmet ya salió")
    assert "Llega hoy entre las 09:30 y las 11:30." in texto
    assert datos["enviado"] == "09:40"

    with Session(engine) as s:
        parada = s.get(Parada, parada_id)
        usuario = s.scalars(select(Usuario).where(Usuario.username == "maria")).one()
        link = s.scalars(select(LinkAcceso).where(LinkAcceso.parada_id == parada_id)).one()
        assert parada is not None and parada.aviso_enviado_en == AHORA
        assert parada.aviso_enviado_por == usuario.id
        assert link.tipo is TipoLink.SEGUIMIENTO
    assert texto.endswith(f"{BASE}/s/{link.token}")
    # El link de HU-14 funciona y muestra el pedido.
    assert cliente.get(f"/api/seguimiento/{link.token}").status_code == 200

    assert pendientes(cliente, ruta_de(engine, parada_id)) == []
    p = cliente.get("/api/panel/tablero?fecha=2026-11-19").json()["rutas"][0]["paradas"][0]
    assert (p["aviso"], p["aviso_texto"], p["aviso_enviado"]) == (
        "ENVIADO",
        "Enviado 09:40",
        "09:40",
    )
    assert p["aviso_pendiente"] is False


def test_enviar_dos_veces_da_409_y_desmarcar_reusa_el_mismo_link(
    cliente: TestClient, engine: Engine
) -> None:
    (parada_id,) = crear_ruta(engine, [{}])
    csrf = entrar(cliente)
    url = f"/api/panel/avisos/paradas/{parada_id}/enviar"
    primero = cliente.post(url, headers=csrf).json()["url_whatsapp"]
    segundo = cliente.post(url, headers=csrf)
    assert segundo.status_code == 409
    assert segundo.json()["detail"] == "El aviso de esta parada ya se envió"

    assert (
        cliente.post(f"/api/panel/avisos/paradas/{parada_id}/desmarcar", headers=csrf).status_code
        == 204
    )
    assert pendientes(cliente, ruta_de(engine, parada_id)) == [parada_id]
    with Session(engine) as s:
        parada = s.get(Parada, parada_id)
        assert parada is not None and parada.aviso_enviado_en is None
        assert parada.aviso_enviado_por is None
    otra_vez = cliente.post(url, headers=csrf).json()["url_whatsapp"]
    assert otra_vez == primero  # el cliente no recibe un link distinto

    r = cliente.post(f"/api/panel/avisos/paradas/{parada_id}/desmarcar", headers=csrf)
    assert r.status_code == 204
    r = cliente.post(f"/api/panel/avisos/paradas/{parada_id}/desmarcar", headers=csrf)
    assert r.status_code == 409


def test_desactivar_y_activar_por_parada(cliente: TestClient, engine: Engine) -> None:
    ids = crear_ruta(engine, [{}, {}, {"telefono": None}])
    csrf = entrar(cliente)
    ruta_id = ruta_de(engine, ids[0])
    assert pendientes(cliente, ruta_id) == ids[:2]

    url = f"/api/panel/avisos/paradas/{ids[0]}/activo"
    assert cliente.put(url, json={"activo": False}, headers=csrf).status_code == 204
    assert pendientes(cliente, ruta_id) == [ids[1]]
    tabla = cliente.get("/api/panel/tablero?fecha=2026-11-19").json()["rutas"][0]["paradas"]
    assert [p["aviso"] for p in tabla] == ["DESACTIVADO", "PENDIENTE", "SIN_TELEFONO"]
    r = cliente.post(f"/api/panel/avisos/paradas/{ids[0]}/enviar", headers=csrf)
    assert (r.status_code, r.json()["detail"]) == (409, "El aviso de esta parada está desactivado")

    assert cliente.put(url, json={"activo": True}, headers=csrf).status_code == 204
    assert pendientes(cliente, ruta_id) == ids[:2]

    sin_tel = cliente.put(
        f"/api/panel/avisos/paradas/{ids[2]}/activo", json={"activo": True}, headers=csrf
    )
    assert (sin_tel.status_code, sin_tel.json()["detail"]) == (
        409,
        "La parada no tiene un teléfono válido",
    )

    cliente.post(f"/api/panel/avisos/paradas/{ids[1]}/enviar", headers=csrf)
    ya = cliente.put(
        f"/api/panel/avisos/paradas/{ids[1]}/activo", json={"activo": False}, headers=csrf
    )
    assert ya.status_code == 409


def test_antes_de_salir_se_puede_desactivar_pero_no_enviar(
    cliente: TestClient, engine: Engine
) -> None:
    (parada_id,) = crear_ruta(engine, [{}], salir=False)
    csrf = entrar(cliente)
    r = cliente.post(f"/api/panel/avisos/paradas/{parada_id}/enviar", headers=csrf)
    assert (r.status_code, r.json()["detail"]) == (409, "La ruta todavía no salió o ya se cerró")
    url = f"/api/panel/avisos/paradas/{parada_id}/activo"
    assert cliente.put(url, json={"activo": False}, headers=csrf).status_code == 204
    with Session(engine) as s:
        assert s.get(Parada, parada_id).aviso_activo is False  # type: ignore[union-attr]


def test_una_parada_entregada_sale_de_pendientes_y_no_se_avisa(
    cliente: TestClient, engine: Engine
) -> None:
    ids = crear_ruta(engine, [{}, {}])
    with Session(engine) as s:
        cambiar_estado(s, ids[0], EstadoParada.ENTREGADA, OrigenEvento.PANEL, AHORA)
        s.commit()
    csrf = entrar(cliente)
    assert pendientes(cliente, ruta_de(engine, ids[0])) == [ids[1]]
    r = cliente.post(f"/api/panel/avisos/paradas/{ids[0]}/enviar", headers=csrf)
    assert (r.status_code, r.json()["detail"]) == (409, "La parada ya no está en camino")


def test_avisos_exigen_sesion_y_csrf(cliente: TestClient, engine: Engine) -> None:
    (parada_id,) = crear_ruta(engine, [{}])
    ruta_id = ruta_de(engine, parada_id)
    enviar = f"/api/panel/avisos/paradas/{parada_id}/enviar"
    assert cliente.get(f"/api/panel/avisos/rutas/{ruta_id}").status_code == 401
    assert cliente.post(enviar).status_code == 401
    entrar(cliente)
    assert cliente.post(enviar).status_code == 403
    assert (
        cliente.put(
            f"/api/panel/avisos/paradas/{parada_id}/activo", json={"activo": False}
        ).status_code
        == 403
    )
    assert cliente.post(f"/api/panel/avisos/paradas/{parada_id}/desmarcar").status_code == 403
    assert pendientes(cliente, ruta_id) == [parada_id]


def test_parada_o_ruta_inexistente_da_404(cliente: TestClient) -> None:
    csrf = entrar(cliente)
    assert cliente.get("/api/panel/avisos/rutas/999").status_code == 404
    assert cliente.post("/api/panel/avisos/paradas/999/enviar", headers=csrf).status_code == 404
    assert cliente.post("/api/panel/avisos/paradas/999/desmarcar", headers=csrf).status_code == 404
    assert (
        cliente.put(
            "/api/panel/avisos/paradas/999/activo", json={"activo": True}, headers=csrf
        ).status_code
        == 404
    )


def test_la_pantalla_del_tablero_trae_los_avisos(cliente: TestClient) -> None:
    entrar(cliente)
    html = cliente.get("/tablero").text
    for texto in (
        "Avisos pendientes",
        "/api/panel/avisos/paradas/",
        "Desmarcar",
        "No avisar",
        "Activar",
    ):
        assert texto in html
