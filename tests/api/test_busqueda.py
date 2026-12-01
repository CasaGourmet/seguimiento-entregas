"""HU-15: buscar un pedido y ver su historial, con sesión y Postgres reales. Datos ficticios."""

import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from datetime import time as hora
from itertools import count
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import reloj
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Parada, Pedido, Ruta, Usuario
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_recorrido import alta_parada, cambiar_estado, salir_ruta

pytestmark = pytest.mark.integracion

CLAVE = "clave-ficticia-1"
DIA = date(2026, 11, 19)
AHORA = datetime(2026, 11, 19, 12, 40, 0, tzinfo=UTC)  # 09:40 ART del 19/11
_NUMEROS = count(1)


@pytest.fixture
def cliente(engine: Engine) -> Iterator[TestClient]:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    with Session(engine) as s:
        crear_usuario(s, "maria", CLAVE)
        crear_usuario(s, "alejo", CLAVE)
        s.commit()
    app.dependency_overrides[get_session] = sesion
    app.dependency_overrides[reloj] = lambda: AHORA
    app.dependency_overrides[ahora] = lambda: AHORA
    yield TestClient(app, base_url="https://testserver", follow_redirects=False)
    app.dependency_overrides.clear()


def entrar(cliente: TestClient, usuario: str = "maria") -> dict[str, str]:
    pagina = cliente.get("/login")
    csrf = re.search(r'name="csrf" value="([^"]+)"', pagina.text).group(1)  # type: ignore[union-attr]
    r = cliente.post("/login", data={"usuario": usuario, "clave": CLAVE, "csrf": csrf})
    assert r.status_code == 303
    buscar = cliente.get("/buscar")
    token = re.search(r'name="csrf-token" content="([^"]+)"', buscar.text).group(1)  # type: ignore[union-attr]
    return {"X-CSRF-Token": token}


def crear(
    engine: Engine,
    *,
    nombre: str | None = "Particular Cliente Ficticio",
    telefono: str | None = "1100000001",
    comprobante: str | None = None,
    fecha: date = DIA,
    repartidor: str | None = None,
    hora_aprox: hora | None = None,
    salir: bool = False,
) -> int:
    """Una ruta ficticia con una parada; devuelve el id de la parada."""
    numero = next(_NUMEROS)
    with Session(engine) as s:
        ruta = Ruta(fecha=fecha, repartidor=repartidor or f"Repartidor Ficticio {numero}")
        s.add(ruta)
        s.flush()
        pedido = Pedido(
            comprobante=comprobante or f"FB0010-{numero:08d}", nombre=nombre, telefono=telefono
        )
        s.add(pedido)
        s.flush()
        parada = alta_parada(s, ruta.id, pedido.id, 1, AHORA)
        parada.hora_aprox = hora_aprox
        parada.localidad = "Ciudad Ficticia"
        parada.direccion = "Calle Ficticia 123 - Ciudad Ficticia"
        if salir:
            salir_ruta(s, ruta.id, OrigenEvento.PANEL, AHORA)
        s.commit()
        return parada.id


def buscar(cliente: TestClient, csrf: dict[str, str], q: str) -> dict[str, Any]:
    r = cliente.post("/api/panel/busqueda", json={"q": q}, headers=csrf)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def ids(datos: dict[str, Any]) -> list[int]:
    return [r["parada_id"] for r in datos["resultados"]]


def test_sin_sesion_no_se_puede_buscar(cliente: TestClient) -> None:
    assert cliente.post("/api/panel/busqueda", json={"q": "maria"}).status_code == 401
    assert cliente.get("/api/panel/busqueda/paradas/1").status_code == 401
    r = cliente.get("/buscar")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_buscar_exige_csrf(cliente: TestClient) -> None:
    entrar(cliente)
    assert cliente.post("/api/panel/busqueda", json={"q": "maria"}).status_code == 403


def test_con_sesion_la_pantalla_abre_y_no_se_guarda_en_cache(cliente: TestClient) -> None:
    entrar(cliente)
    r = cliente.get("/buscar")
    assert r.status_code == 200
    assert "Buscar un pedido" in r.text and r.headers["cache-control"] == "no-store"
    assert "Buscar un pedido" in cliente.get("/").text  # enlace desde el panel
    assert "/buscar" in cliente.get("/tablero").text


@pytest.mark.parametrize("q", ["", "ab", "  a  ", "a b"])
def test_menos_de_3_caracteres_se_rechaza(cliente: TestClient, q: str) -> None:
    csrf = entrar(cliente)
    r = cliente.post("/api/panel/busqueda", json={"q": q}, headers=csrf)
    assert r.status_code == 422
    assert "3 caracteres" in r.json()["detail"]


def test_maria_encuentra_maria_sin_importar_tildes_ni_mayusculas(
    cliente: TestClient, engine: Engine
) -> None:
    csrf = entrar(cliente)
    maria = crear(engine, nombre="Particular María Ficticia")
    crear(engine, nombre="Particular Pedro Ficticio")
    assert ids(buscar(cliente, csrf, "maria")) == [maria]
    assert ids(buscar(cliente, csrf, "MARÍA fic")) == [maria]


def test_el_telefono_se_encuentra_por_digitos(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    esta = crear(engine, telefono="1100000001")
    crear(engine, telefono="1100000002")
    assert ids(buscar(cliente, csrf, "0000001")) == [esta]
    assert ids(buscar(cliente, csrf, "11 0000-0001")) == [esta]


def test_el_comprobante_se_encuentra_entero_o_en_parte(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    este = crear(engine, comprobante="FB0010-00009001")
    crear(engine, comprobante="FB0010-00009002")
    assert ids(buscar(cliente, csrf, "FB0010-00009001")) == [este]
    assert ids(buscar(cliente, csrf, "fb001000009001")) == [este]
    assert ids(buscar(cliente, csrf, "9001")) == [este]


def test_cada_resultado_trae_fecha_ruta_estado_franja_y_ultimo_evento(
    cliente: TestClient, engine: Engine
) -> None:
    csrf = entrar(cliente)
    parada = crear(
        engine,
        nombre="Particular Ana Ficticia",
        repartidor="Sergio Ficticio",
        hora_aprox=hora(10, 50),
        salir=True,
    )
    (r,) = buscar(cliente, csrf, "ana fic")["resultados"]
    assert r["parada_id"] == parada
    assert r["fecha"] == "19/11/2026"
    assert r["ruta"] == "Sergio Ficticio"
    assert r["estado"] == "LLEGANDO" and r["estado_texto"] == "Llegando"
    assert r["franja"] == "entre las 10:30 y las 12:30"
    assert r["ultimo_evento"] == "19/11/2026 09:40"  # 12:40 UTC = 09:40 ART
    assert r["cliente"] == "Particular Ana Ficticia" and r["localidad"] == "Ciudad Ficticia"


def test_la_parada_sin_eventos_no_tiene_ultimo_evento(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    with Session(engine) as s:
        ruta = Ruta(fecha=DIA, repartidor="Ficticio Sin Eventos")
        s.add(ruta)
        pedido = Pedido(comprobante="FB0010-00000777", nombre="Particular Sin Eventos")
        s.add(pedido)
        s.flush()
        s.add(Parada(ruta_id=ruta.id, pedido_id=pedido.id, orden=1))
        s.commit()
    (r,) = buscar(cliente, csrf, "sin eventos")["resultados"]
    assert r["ultimo_evento"] is None and r["franja"] == "durante el día"


def test_solo_busca_en_los_ultimos_60_dias(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    justo = crear(engine, nombre="Particular Borde Ficticio", fecha=DIA - timedelta(days=60))
    crear(engine, nombre="Particular Borde Ficticio", fecha=DIA - timedelta(days=61))
    assert ids(buscar(cliente, csrf, "borde ficticio")) == [justo]


def test_del_mas_nuevo_al_mas_viejo_y_hasta_20(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    creadas = [
        crear(engine, nombre="Particular Repetido Ficticio", fecha=DIA - timedelta(days=dias))
        for dias in range(25)
    ]
    r = buscar(cliente, csrf, "repetido")
    assert r["total"] == 20 and r["hay_mas"] is True
    assert ids(r) == creadas[:20]  # hoy primero; las 5 más viejas quedan afuera
    fechas = [x["fecha"] for x in r["resultados"]]
    assert fechas[0] == "19/11/2026" and fechas[1] == "18/11/2026"


def test_con_exactamente_20_no_avisa_que_hay_mas(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    for _ in range(20):
        crear(engine, nombre="Particular Justo Ficticio")
    r = buscar(cliente, csrf, "justo ficticio")
    assert r["total"] == 20 and r["hay_mas"] is False


def test_el_mismo_dia_va_primero_la_parada_mas_nueva(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    primera = crear(engine, nombre="Particular Mellizo Ficticio")
    segunda = crear(engine, nombre="Particular Mellizo Ficticio")
    assert ids(buscar(cliente, csrf, "mellizo")) == [segunda, primera]


def test_sin_coincidencias_la_lista_viene_vacia(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    crear(engine)
    r = buscar(cliente, csrf, "nadie se llama asi")
    assert r == {"total": 0, "hay_mas": False, "resultados": []}


def test_una_entrega_marcada_por_el_repartidor_y_corregida_por_el_panel_muestra_los_dos_eventos(
    cliente: TestClient, engine: Engine
) -> None:
    entrar(cliente)
    parada = crear(
        engine,
        nombre="Particular Corregida Ficticia",
        repartidor="Sergio Ficticio",
        hora_aprox=hora(9, 40),
        salir=True,
    )
    with Session(engine) as s:
        alejo = s.scalars(select(Usuario).where(Usuario.username == "alejo")).one().id
        cambiar_estado(
            s,
            parada,
            EstadoParada.ENTREGADA,
            OrigenEvento.REPARTIDOR,
            AHORA + timedelta(minutes=30),
        )
        cambiar_estado(
            s,
            parada,
            EstadoParada.NO_ENTREGADA,
            OrigenEvento.PANEL,
            AHORA + timedelta(hours=1),
            usuario_id=alejo,
            motivo=MotivoNoEntrega.NO_HABIA_NADIE,
        )
        s.commit()

    d = cliente.get(f"/api/panel/busqueda/paradas/{parada}").json()
    assert d["estado"] == "NO_ENTREGADA" and d["comprobante"].startswith("FB0010-")
    historial = d["historial"]
    assert [(e["anterior"], e["nuevo"], e["origen"], e["quien"]) for e in historial] == [
        (None, "Programada", "Importación", "—"),
        ("Programada", "En camino", "Panel", "—"),
        ("En camino", "Llegando", "Automático", "Sistema"),
        ("Llegando", "Entregada", "Repartidor", "Sergio Ficticio"),
        ("Entregada", "No entregada", "Panel", "alejo"),
    ]
    entrega, correccion = historial[-2], historial[-1]
    assert (entrega["nuevo"], entrega["origen"], entrega["quien"]) == (
        "Entregada",
        "Repartidor",
        "Sergio Ficticio",
    )
    assert (correccion["anterior"], correccion["nuevo"], correccion["origen"]) == (
        "Entregada",
        "No entregada",
        "Panel",
    )
    assert correccion["quien"] == "alejo" and correccion["motivo"] == "No responde"
    assert entrega["cuando"] == "19/11/2026 10:10"  # 13:10 UTC = 10:10 ART
    assert correccion["cuando"] == "19/11/2026 10:40"


def test_el_detalle_trae_los_datos_de_la_parada(cliente: TestClient, engine: Engine) -> None:
    entrar(cliente)
    parada = crear(engine, nombre="Particular Detalle Ficticio", telefono="1100000009")
    d = cliente.get(f"/api/panel/busqueda/paradas/{parada}").json()
    assert d["cliente"] == "Particular Detalle Ficticio" and d["telefono"] == "1100000009"
    assert d["direccion"] == "Calle Ficticia 123 - Ciudad Ficticia"
    assert d["pago"] == "Sin dato"
    assert d["ruta"].startswith("Repartidor Ficticio") and d["fecha"] == "19/11/2026"
    (alta,) = d["historial"]  # el alta de la parada es su primer evento
    assert (alta["anterior"], alta["nuevo"]) == (None, "Programada")
    assert cliente.get(f"/api/panel/busqueda/paradas/{parada}").headers["cache-control"] == (
        "no-store"
    )


def test_el_detalle_de_una_parada_inexistente_da_404(cliente: TestClient) -> None:
    entrar(cliente)
    assert cliente.get("/api/panel/busqueda/paradas/999999").status_code == 404


def test_un_pedido_purgado_se_encuentra_por_comprobante(
    cliente: TestClient, engine: Engine
) -> None:
    """RN-18: sin nombre ni teléfono el pedido igual se encuentra por su comprobante."""
    csrf = entrar(cliente)
    parada = crear(engine, nombre=None, telefono=None, comprobante="FB0010-00004444")
    (r,) = buscar(cliente, csrf, "4444")["resultados"]
    assert r["parada_id"] == parada and r["cliente"] is None
    assert cliente.get(f"/api/panel/busqueda/paradas/{parada}").json()["telefono"] is None
