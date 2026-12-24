"""HU-13 y HU-13c: avisos al cliente desde el panel, con sesión y Postgres reales. Ficticios."""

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
from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento, TipoLink
from seguimiento.dominio.tipo_cliente import TipoCliente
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


def crear_ruta(
    engine: Engine, clientes: list[dict[str, Any]], salir: bool = True, fecha: date = DIA
) -> list[int]:
    """Ruta ficticia (del 19/11 si no se dice otra fecha); devuelve los ids de parada en orden."""
    with Session(engine) as s:
        ruta = Ruta(fecha=fecha, repartidor=f"Repartidor Ficticio {next(_NUMEROS)}")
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
            parada.tipo_cliente = datos.get("tipo_cliente")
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
    # Ruta sin salir: los mismos 24 están pendientes, pero del aviso de preparación (RN-22).
    antes = cliente.get(f"/api/panel/avisos/rutas/{ruta_id}").json()
    assert antes["total"] == 24
    assert {p["tipo"] for p in antes["pendientes"]} == {"PREPARACION"}
    assert (
        cliente.post(f"/api/panel/tablero/rutas/{ruta_id}/salida", headers=csrf).status_code == 204
    )

    r = cliente.get(f"/api/panel/avisos/rutas/{ruta_id}").json()
    assert r["total"] == 24
    assert {p["tipo"] for p in r["pendientes"]} == {"SALIO"}
    ordenes = [p["orden"] for p in r["pendientes"]]
    assert ordenes == sorted(ordenes) and 8 not in ordenes and 22 not in ordenes
    tablero = cliente.get("/api/panel/tablero?fecha=2026-11-19").json()["rutas"][0]
    assert tablero["avisos_pendientes"] == 24


def test_enviar_arma_el_link_de_whatsapp_y_lo_registra(cliente: TestClient, engine: Engine) -> None:
    (parada_id,) = crear_ruta(
        engine,
        [
            {
                "telefono": "1100000000",
                "hora": hora(9, 55),
                "nombre": "Particular Juana Ficticia",
                "tipo_cliente": TipoCliente.PARTICULAR,
            }
        ],
    )
    csrf = entrar(cliente)
    r = cliente.post(f"/api/panel/avisos/paradas/{parada_id}/enviar", headers=csrf)
    assert r.status_code == 200, r.text
    datos = r.json()
    partes = urlsplit(datos["url_whatsapp"])
    assert (partes.netloc, partes.path) == ("web.whatsapp.com", "/send")
    assert parse_qs(partes.query)["phone"] == ["5491100000000"]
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
    assert f"{BASE}/s/{link.token}\n\n" in texto
    assert "Por favor, no respondas a este chat." in texto
    assert texto.endswith("+54 9 11 5016-2191.")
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


MANANA = date(2026, 11, 20)  # viernes; AHORA es el jueves 19/11


def _token(engine: Engine, parada_id: int) -> str:
    with Session(engine) as s:
        return s.scalars(select(LinkAcceso.token).where(LinkAcceso.parada_id == parada_id)).one()


def test_antes_de_salir_se_puede_desactivar(cliente: TestClient, engine: Engine) -> None:
    (parada_id,) = crear_ruta(engine, [{}], salir=False)
    csrf = entrar(cliente)
    url = f"/api/panel/avisos/paradas/{parada_id}/activo"
    assert cliente.put(url, json={"activo": False}, headers=csrf).status_code == 204
    with Session(engine) as s:
        assert s.get(Parada, parada_id).aviso_activo is False  # type: ignore[union-attr]
    r = cliente.post(f"/api/panel/avisos/paradas/{parada_id}/enviar", headers=csrf)
    assert (r.status_code, r.json()["detail"]) == (409, "El aviso de esta parada está desactivado")


def test_preparacion_el_dia_anterior_manda_el_link_sin_horario(
    cliente: TestClient, engine: Engine
) -> None:
    """RN-22: con la hoja de mañana cargada, el aviso dice "en preparación" y lleva el link."""
    (parada_id,) = crear_ruta(
        engine,
        [
            {
                "hora": hora(9, 55),
                "nombre": "Particular Juana Ficticia",
                "telefono": "1100000000",
                "tipo_cliente": TipoCliente.CONSUMIDOR_FINAL,
            }
        ],
        salir=False,
        fecha=MANANA,
    )
    csrf = entrar(cliente)
    ruta_id = ruta_de(engine, parada_id)
    assert pendientes(cliente, ruta_id) == [parada_id]
    r = cliente.post(f"/api/panel/avisos/paradas/{parada_id}/enviar", headers=csrf)
    assert r.status_code == 200, r.text
    datos = r.json()
    token = _token(engine, parada_id)
    assert datos["tipo"] == "PREPARACION"
    texto = datos["texto"]
    assert texto.startswith("¡Hola Juana Ficticia! Tu pedido de Casa Gourmet está en preparación")
    assert "mañana, viernes 20/11. Acá vas a ver cuándo sale y cuándo llega:" in texto
    assert f"{BASE}/s/{token}\n\n" in texto
    assert "Por favor, no respondas a este chat." in texto
    assert texto.endswith("+54 9 11 5016-2191.")
    assert parse_qs(urlsplit(datos["url_whatsapp"]).query)["text"] == [texto]
    assert pendientes(cliente, ruta_id) == []

    vista = cliente.get(f"/api/seguimiento/{token}").json()
    assert vista["estado"] == "PROGRAMADA"
    assert vista["estado_texto"] == "Tu pedido está en preparación"
    assert vista["fecha"] == "20/11/2026"
    assert vista["franja"] is None

    assert "Avisos de preparación" in cliente.get("/tablero").text
    tablero = cliente.get("/api/panel/tablero?fecha=2026-11-20").json()["rutas"][0]
    assert tablero["paradas"][0]["aviso"] == "ENVIADO"
    assert tablero["avisos_pendientes"] == 0


def test_con_preparacion_enviada_al_salir_no_hay_segundo_aviso_y_el_link_es_el_mismo(
    cliente: TestClient, engine: Engine
) -> None:
    """Un solo mensaje por cliente: el link de preparación pasa solo a "salió" (RN-22)."""
    ids = crear_ruta(engine, [{"hora": hora(10, 0)}, {"hora": hora(11, 0)}], salir=False)
    csrf = entrar(cliente)
    ruta_id = ruta_de(engine, ids[0])
    assert (
        cliente.post(f"/api/panel/avisos/paradas/{ids[0]}/enviar", headers=csrf).json()["tipo"]
        == "PREPARACION"
    )
    token = _token(engine, ids[0])
    assert cliente.get(f"/api/seguimiento/{token}").json()["estado"] == "PROGRAMADA"

    assert (
        cliente.post(f"/api/panel/tablero/rutas/{ruta_id}/salida", headers=csrf).status_code == 204
    )
    # Solo queda pendiente la parada que no recibió el de preparación, y con el de "salió".
    r = cliente.get(f"/api/panel/avisos/rutas/{ruta_id}").json()
    assert [(p["parada_id"], p["tipo"]) for p in r["pendientes"]] == [(ids[1], "SALIO")]
    otra = cliente.post(f"/api/panel/avisos/paradas/{ids[0]}/enviar", headers=csrf)
    assert (otra.status_code, otra.json()["detail"]) == (
        409,
        "El aviso de esta parada ya se envió",
    )
    vista = cliente.get(f"/api/seguimiento/{token}").json()
    assert vista["estado"] in ("EN_CAMINO", "LLEGANDO")
    assert vista["franja"] is not None
    with Session(engine) as s:
        links = s.scalars(select(LinkAcceso).where(LinkAcceso.parada_id == ids[0])).all()
        assert [link.token for link in links] == [token]


def test_ruta_sin_salir_de_un_dia_que_ya_paso_no_se_avisa(
    cliente: TestClient, engine: Engine
) -> None:
    (parada_id,) = crear_ruta(engine, [{}], salir=False, fecha=date(2026, 11, 18))
    csrf = entrar(cliente)
    assert pendientes(cliente, ruta_de(engine, parada_id)) == []
    r = cliente.post(f"/api/panel/avisos/paradas/{parada_id}/enviar", headers=csrf)
    assert (r.status_code, r.json()["detail"]) == (409, "La ruta es de un día que ya pasó")


@pytest.mark.parametrize("como_se_cae", [EstadoParada.QUITADA, EstadoParada.NO_ENTREGADA])
def test_si_el_pedido_pasa_a_otro_dia_sigue_con_el_mismo_link(
    cliente: TestClient, engine: Engine, como_se_cae: EstadoParada
) -> None:
    """Quitado de una hoja (o no entregado) y cargado en la de otro día: mismo link (RN-22)."""
    (vieja,) = crear_ruta(engine, [{}], salir=como_se_cae is EstadoParada.NO_ENTREGADA)
    csrf = entrar(cliente)
    assert (
        cliente.post(f"/api/panel/avisos/paradas/{vieja}/enviar", headers=csrf).status_code == 200
    )
    token = _token(engine, vieja)
    with Session(engine) as s:
        if como_se_cae is EstadoParada.QUITADA:  # la reimportación de la hoja la quita
            cambiar_estado(s, vieja, como_se_cae, OrigenEvento.IMPORTACION, AHORA)
        else:
            cambiar_estado(
                s, vieja, como_se_cae, OrigenEvento.PANEL, AHORA, motivo=MotivoNoEntrega.OTRO
            )
        pedido_id = s.get(Parada, vieja).pedido_id  # type: ignore[union-attr]
        ruta = Ruta(fecha=MANANA, repartidor="Repartidor Ficticio Otro Día")
        s.add(ruta)
        s.flush()
        nueva = alta_parada(s, ruta.id, pedido_id, 1, AHORA).id
        s.get(Parada, nueva).aviso_activo = True  # type: ignore[union-attr]
        s.commit()

    # El aviso de la parada nueva queda pendiente (hay que contarle la fecha nueva) pero
    # manda el mismo link, que ahora muestra el día nuevo.
    assert pendientes(cliente, ruta_de(engine, nueva)) == [nueva]
    r = cliente.post(f"/api/panel/avisos/paradas/{nueva}/enviar", headers=csrf).json()
    assert f"{BASE}/s/{token}\n\n" in r["texto"]
    vista = cliente.get(f"/api/seguimiento/{token}").json()
    assert (vista["estado"], vista["fecha"]) == ("PROGRAMADA", "20/11/2026")
    with Session(engine) as s:
        assert s.scalars(select(LinkAcceso)).all()[0].parada_id == nueva
        assert len(s.scalars(select(LinkAcceso)).all()) == 1


def test_un_pedido_entregado_no_cede_su_link(cliente: TestClient, engine: Engine) -> None:
    (vieja,) = crear_ruta(engine, [{}])
    csrf = entrar(cliente)
    cliente.post(f"/api/panel/avisos/paradas/{vieja}/enviar", headers=csrf)
    token = _token(engine, vieja)
    with Session(engine) as s:
        cambiar_estado(s, vieja, EstadoParada.ENTREGADA, OrigenEvento.PANEL, AHORA)
        pedido_id = s.get(Parada, vieja).pedido_id  # type: ignore[union-attr]
        ruta = Ruta(fecha=MANANA, repartidor="Repartidor Ficticio Otro Día")
        s.add(ruta)
        s.flush()
        nueva = alta_parada(s, ruta.id, pedido_id, 1, AHORA).id
        s.get(Parada, nueva).aviso_activo = True  # type: ignore[union-attr]
        s.commit()
    r = cliente.post(f"/api/panel/avisos/paradas/{nueva}/enviar", headers=csrf).json()
    assert f"{BASE}/s/{token}" not in r["texto"]
    assert cliente.get(f"/api/seguimiento/{token}").json()["estado"] == "ENTREGADA"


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


def test_confirmar_kommo_registra_una_sola_vez_con_sesion_y_csrf(
    cliente: TestClient, engine: Engine
) -> None:
    (pc, mayorista) = crear_ruta(
        engine,
        [
            {"tipo_cliente": TipoCliente.CONSUMIDOR_FINAL},
            {"tipo_cliente": TipoCliente.MAYORISTA},
        ],
    )
    url = f"/api/panel/avisos/paradas/{pc}/confirmar-kommo"
    assert cliente.post(url).status_code in (401, 403)
    csrf = entrar(cliente)
    assert cliente.post(url).status_code == 403
    assert (
        cliente.post(
            f"/api/panel/avisos/paradas/{mayorista}/confirmar-kommo", headers=csrf
        ).status_code
        == 409
    )
    assert pendientes(cliente, ruta_de(engine, pc)) == [pc, mayorista]
    assert cliente.post(url, headers=csrf).status_code == 204
    assert cliente.post(url, headers=csrf).status_code == 409
    assert pendientes(cliente, ruta_de(engine, pc)) == [mayorista]
    with Session(engine) as sesion:
        parada = sesion.get_one(Parada, pc)
        assert parada.aviso_enviado_en == AHORA
        assert parada.aviso_enviado_por == sesion.scalars(select(Usuario.id)).one()
        assert sesion.scalars(select(LinkAcceso).where(LinkAcceso.parada_id == pc)).first() is None


def _mensaje(cliente: TestClient, parada_id: int, csrf: dict[str, str] | None = None) -> Any:
    return cliente.post(f"/api/panel/avisos/paradas/{parada_id}/mensaje", headers=csrf or {})


def test_mensaje_para_copiar_sirve_sin_telefono_y_no_marca_el_aviso(
    cliente: TestClient, engine: Engine
) -> None:
    """Cuando el teléfono falta, el panel copia el mismo texto que arma el botón de WhatsApp."""
    sin_tel, con_tel = crear_ruta(
        engine,
        [
            {"hora": hora(9, 30), "nombre": "Particular Juana Ficticia", "telefono": None},
            {"hora": hora(9, 30), "nombre": "Particular Juana Ficticia"},
        ],
    )
    csrf = entrar(cliente)
    r = _mensaje(cliente, sin_tel, csrf)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    datos = r.json()
    token = _token(engine, sin_tel)
    assert datos["url_seguimiento"] == f"{BASE}/s/{token}"
    assert datos["tipo"] == "SALIO"
    assert datos["tiene_telefono"] is False
    assert datos["texto"].startswith("¡Hola Juana Ficticia! Tu pedido de Casa Gourmet ya salió")
    assert f"{BASE}/s/{token}\n\n" in datos["texto"]
    assert datos["texto"].endswith("+54 9 11 5610-2677.")
    # Es el mismo texto que arma el botón de WhatsApp para una parada con teléfono.
    enviado = cliente.post(f"/api/panel/avisos/paradas/{con_tel}/enviar", headers=csrf).json()
    assert enviado["texto"].replace(_token(engine, con_tel), token) == datos["texto"]
    # No toca el aviso: la parada sigue sin enviar.
    with Session(engine) as s:
        parada = s.get(Parada, sin_tel)
        assert parada is not None and parada.aviso_enviado_en is None
    # El link es el que ya existe: pedirlo de nuevo no hace otro.
    assert _mensaje(cliente, sin_tel, csrf).json()["url_seguimiento"] == datos["url_seguimiento"]
    with Session(engine) as s:
        assert len(s.scalars(select(LinkAcceso).where(LinkAcceso.parada_id == sin_tel)).all()) == 1


def test_mensaje_antes_de_salir_es_el_de_preparacion_y_comparte_link_con_el_aviso(
    cliente: TestClient, engine: Engine
) -> None:
    (parada_id,) = crear_ruta(
        engine, [{"nombre": "Particular Juana Ficticia"}], salir=False, fecha=MANANA
    )
    csrf = entrar(cliente)
    datos = _mensaje(cliente, parada_id, csrf).json()
    assert datos["tipo"] == "PREPARACION"
    assert "está en preparación y lo entregamos mañana, viernes 20/11" in datos["texto"]
    enviado = cliente.post(f"/api/panel/avisos/paradas/{parada_id}/enviar", headers=csrf).json()
    assert enviado["texto"] == datos["texto"]  # un solo link por cliente (RN-22)


def test_mensaje_de_una_parada_entregada_da_solo_el_link_y_una_quitada_da_409(
    cliente: TestClient, engine: Engine
) -> None:
    entregada, quitada = crear_ruta(engine, [{}, {}])
    with Session(engine) as s:
        cambiar_estado(s, entregada, EstadoParada.ENTREGADA, OrigenEvento.PANEL, AHORA)
        cambiar_estado(s, quitada, EstadoParada.QUITADA, OrigenEvento.IMPORTACION, AHORA)
        s.commit()
    csrf = entrar(cliente)
    datos = _mensaje(cliente, entregada, csrf).json()
    assert datos["texto"] is None and datos["tipo"] is None
    assert datos["url_seguimiento"].startswith(f"{BASE}/s/")
    r = _mensaje(cliente, quitada, csrf)
    assert r.status_code == 409
    with Session(engine) as s:
        assert s.scalars(select(LinkAcceso).where(LinkAcceso.parada_id == quitada)).first() is None
    assert _mensaje(cliente, 999999, csrf).status_code == 404


def test_mensaje_exige_sesion_y_proteccion_csrf(cliente: TestClient, engine: Engine) -> None:
    (parada_id,) = crear_ruta(engine, [{}])
    assert _mensaje(cliente, parada_id).status_code == 401
    entrar(cliente)
    assert _mensaje(cliente, parada_id).status_code == 403
    with Session(engine) as s:
        assert s.scalars(select(LinkAcceso)).first() is None  # sin permiso no se crea nada


def test_el_tablero_ofrece_copiar_pero_no_trae_ningun_link(
    cliente: TestClient, engine: Engine
) -> None:
    sin_tel, con_tel, entregada, quitada = crear_ruta(engine, [{"telefono": None}, {}, {}, {}])
    with Session(engine) as s:
        cambiar_estado(s, entregada, EstadoParada.ENTREGADA, OrigenEvento.PANEL, AHORA)
        cambiar_estado(s, quitada, EstadoParada.QUITADA, OrigenEvento.IMPORTACION, AHORA)
        s.commit()
    csrf = entrar(cliente)
    assert _mensaje(cliente, con_tel, csrf).status_code == 200  # ya hay un link creado
    crudo = cliente.get("/api/panel/tablero?fecha=2026-11-19")
    paradas = {p["id"]: p for p in crudo.json()["rutas"][0]["paradas"]}
    assert (paradas[sin_tel]["link_disponible"], paradas[sin_tel]["mensaje_disponible"]) == (
        True,
        True,
    )
    assert (paradas[entregada]["link_disponible"], paradas[entregada]["mensaje_disponible"]) == (
        True,
        False,
    )
    assert paradas[quitada]["link_disponible"] is False
    assert "/s/" not in crudo.text and _token(engine, con_tel) not in crudo.text
    pagina = cliente.get("/tablero").text
    assert "Copiar link" in pagina and "Copiar mensaje" in pagina
