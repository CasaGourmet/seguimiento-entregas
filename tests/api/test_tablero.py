"""HU-03: tablero del día por la API y la pantalla, con sesión real y Postgres real."""

import re
import shutil
import statistics
import subprocess
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime
from datetime import time as hora
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import reloj
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import (
    Cobro,
    EstadoParada,
    FormaPago,
    MotivoNoEntrega,
    OrigenEvento,
)
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta, Usuario
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_recorrido import alta_parada, cambiar_estado, salir_ruta

pytestmark = pytest.mark.integracion

CLAVE = "clave-ficticia-1"
_NUMEROS = count(1)  # comprobantes ficticios únicos
DIA = date(2026, 11, 19)
AHORA = datetime(2026, 11, 19, 12, 30, 15, tzinfo=UTC)  # 09:30:15 ART del 19/11


@pytest.fixture
def cliente(engine: Engine) -> Iterator[TestClient]:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    with Session(engine) as s:
        crear_usuario(s, "maria", CLAVE)
        s.commit()
    app.dependency_overrides[get_session] = sesion
    app.dependency_overrides[reloj] = lambda: AHORA
    app.dependency_overrides[ahora] = lambda: AHORA  # el del link del repartidor
    yield TestClient(app, base_url="https://testserver", follow_redirects=False)
    app.dependency_overrides.clear()


def entrar(cliente: TestClient) -> None:
    pagina = cliente.get("/login")
    csrf = re.search(r'name="csrf" value="([^"]+)"', pagina.text).group(1)  # type: ignore[union-attr]
    r = cliente.post("/login", data={"usuario": "maria", "clave": CLAVE, "csrf": csrf})
    assert r.status_code == 303


def csrf_tablero(cliente: TestClient) -> dict[str, str]:
    pagina = cliente.get("/tablero")
    token = re.search(r'name="csrf-token" content="([^"]+)"', pagina.text)
    assert token is not None
    return {"X-CSRF-Token": token.group(1)}


@pytest.fixture
def ruta_para_salir(engine: Engine) -> tuple[int, dict[int, int]]:
    with Session(engine) as s:
        ruta = Ruta(fecha=DIA, repartidor="Repartidor Ficticio")
        s.add(ruta)
        s.flush()
        paradas = {}
        # El orden de creación es distinto del orden de la hoja y falta el 1.
        for orden in (4, 2):
            pedido = Pedido(comprobante=f"FB0010-{next(_NUMEROS):08d}")
            s.add(pedido)
            s.flush()
            paradas[orden] = alta_parada(s, ruta.id, pedido.id, orden, AHORA).id
        ruta_id = ruta.id
        s.commit()
    return ruta_id, paradas


def test_salida_manual_registra_eventos_y_respeta_el_menor_orden_guardado(
    cliente: TestClient, engine: Engine, ruta_para_salir: tuple[int, dict[int, int]]
) -> None:
    ruta_id, paradas = ruta_para_salir
    url = f"/api/panel/tablero/rutas/{ruta_id}/salida"
    entrar(cliente)
    headers = csrf_tablero(cliente)

    assert cliente.post(url, headers=headers).status_code == 204
    ruta = cliente.get("/api/panel/tablero").json()["rutas"][0]
    assert ruta["estado"] == "EN_CAMINO"
    assert [(p["orden"], p["estado"]) for p in ruta["paradas"]] == [
        (2, "LLEGANDO"),
        (4, "EN_CAMINO"),
    ]

    assert cliente.post(url, headers=headers).status_code == 409
    with Session(engine) as s:
        usuario = s.scalars(select(Usuario).where(Usuario.username == "maria")).one()
        eventos = s.scalars(select(Evento).order_by(Evento.id)).all()
        assert [(e.parada_id, e.estado_nuevo.value) for e in eventos[:2]] == [
            (paradas[4], "PROGRAMADA"),
            (paradas[2], "PROGRAMADA"),
        ]
        assert [
            (
                e.parada_id,
                e.estado_anterior.value,
                e.estado_nuevo.value,
                e.origen.value,
                e.usuario_id,
            )
            for e in eventos[2:]
        ] == [
            (paradas[2], "PROGRAMADA", "EN_CAMINO", "PANEL", usuario.id),
            (paradas[4], "PROGRAMADA", "EN_CAMINO", "PANEL", usuario.id),
            (paradas[2], "EN_CAMINO", "LLEGANDO", "AUTOMATICO", None),
        ]


def test_salida_manual_exige_sesion_y_proteccion_csrf(
    cliente: TestClient, ruta_para_salir: tuple[int, dict[int, int]]
) -> None:
    ruta_id, _ = ruta_para_salir
    url = f"/api/panel/tablero/rutas/{ruta_id}/salida"
    assert cliente.post(url).status_code == 401
    entrar(cliente)
    assert cliente.post(url).status_code == 403
    assert cliente.get("/api/panel/tablero").json()["rutas"][0]["estado"] == "PROGRAMADA"


def test_marcar_salida_de_una_ruta_inexistente_da_404(cliente: TestClient) -> None:
    entrar(cliente)
    r = cliente.post("/api/panel/tablero/rutas/999/salida", headers=csrf_tablero(cliente))
    assert r.status_code == 404


def crear_ruta(
    s: Session,
    fecha: date,
    repartidor: str,
    clientes: list[dict[str, Any]],
    salida: hora | None = None,
) -> Ruta:
    ruta = Ruta(fecha=fecha, repartidor=repartidor, hora_salida=salida, lugar_salida="Fábrica")
    s.add(ruta)
    s.flush()
    for orden, datos in enumerate(clientes, start=1):
        pedido = Pedido(
            comprobante=f"FB0010-{next(_NUMEROS):08d}",
            nombre=datos.get("nombre", f"Cliente Ficticio {orden}"),
            telefono=datos.get("telefono"),
        )
        s.add(pedido)
        s.flush()
        parada = alta_parada(s, ruta.id, pedido.id, orden, AHORA)
        parada.localidad = datos.get("localidad", "Ciudad Ficticia")
        parada.hora_aprox = datos.get("hora")
        parada.forma_pago = datos.get("pago", FormaPago.TRANSFERENCIA)
        parada.cobro = datos.get("cobro", Cobro.NO_APLICA)
        parada.aviso_activo = datos.get("aviso", datos.get("telefono") is not None)
    return ruta


def test_sin_sesion_no_hay_tablero(cliente: TestClient) -> None:
    assert cliente.get("/api/panel/tablero").status_code == 401
    r = cliente.get("/tablero")
    assert (r.status_code, r.headers["location"]) == (303, "/login")


def test_la_pantalla_carga_con_sesion_y_esta_en_la_portada(cliente: TestClient) -> None:
    entrar(cliente)
    assert 'href="/tablero"' in cliente.get("/").text
    r = cliente.get("/tablero")
    assert r.status_code == 200
    assert 'data-hoy="2026-11-19"' in r.text  # hoy en Argentina, no el reloj de la PC
    assert "setInterval(cargar, 30000)" in r.text  # RF-11
    assert r.headers["cache-control"] == "no-store"


def test_dia_sin_rutas(cliente: TestClient) -> None:
    entrar(cliente)
    r = cliente.get("/api/panel/tablero")
    assert r.status_code == 200
    assert r.json() == {
        "resumen_dia": dict.fromkeys(
            (
                "total",
                "entregados",
                "en_camino",
                "llegando",
                "no_entregados",
                "programados",
                "avisos_pendientes",
                "kommo_sincronizados",
                "kommo_total",
                "cobros_pendientes",
            ),
            0,
        ),
        "fecha": "2026-11-19",
        "fecha_texto": "19/11/2026",
        "es_hoy": True,
        "actualizado": "09:30:15",
        "sin_clasificar": 0,
        "aviso_sin_clasificar": None,
        "rutas": [],
    }


def test_fecha_invalida_se_rechaza(cliente: TestClient) -> None:
    entrar(cliente)
    assert cliente.get("/api/panel/tablero?fecha=ayer").status_code == 422


def test_rutas_paradas_conteo_y_avisos(cliente: TestClient, engine: Engine) -> None:
    with Session(engine) as s:
        sergio = crear_ruta(
            s,
            DIA,
            "Sergio",
            [
                {"nombre": "Ana Ficticia", "telefono": "1100000001", "hora": hora(9, 55)},
                {"telefono": "1100000002", "aviso": False},  # desactivado a mano
                {"pago": FormaPago.EFECTIVO, "cobro": Cobro.SIN_DATO},  # sin teléfono
                {"telefono": "1100000004", "pago": FormaPago.ABONADO},
            ],
            salida=hora(9, 30),
        )
        crear_ruta(s, DIA, "Bruno", [{"telefono": "1100000005"}], salida=hora(8, 0))
        crear_ruta(s, date(2026, 11, 20), "Otro Dia", [{"telefono": "1100000006"}])
        s.flush()
        salir_ruta(s, sergio.id, OrigenEvento.PANEL, AHORA)
        primera = s.query(Parada).filter_by(ruta_id=sergio.id, orden=1).one().id
        cambiar_estado(s, primera, EstadoParada.ENTREGADA, OrigenEvento.PANEL, AHORA)
        s.commit()
    entrar(cliente)

    datos = cliente.get("/api/panel/tablero?fecha=2026-11-19").json()
    assert datos["es_hoy"] is True
    assert datos["resumen_dia"] == {
        "total": 5,
        "entregados": 1,
        "en_camino": 2,
        "llegando": 1,
        "no_entregados": 0,
        "programados": 1,
        "avisos_pendientes": 2,
        "kommo_sincronizados": 0,
        "kommo_total": 0,
        "cobros_pendientes": 0,
    }
    assert [r["repartidor"] for r in datos["rutas"]] == ["Bruno", "Sergio"]  # sale antes, primero
    bruno, sergio_json = datos["rutas"]
    assert bruno["estado"] == "PROGRAMADA"
    assert bruno["estado_texto"] == "Sin salir"
    assert sergio_json["salida"] == "09:30"
    assert sergio_json["lugar_salida"] == "Fábrica"
    assert sergio_json["estado"] == "EN_CAMINO"
    assert sergio_json["total"] == 4
    assert sergio_json["conteo"] == {"ENTREGADA": 1, "LLEGANDO": 1, "EN_CAMINO": 2}
    assert sergio_json["resumen"] == "1 entregada, 1 llegando, 2 en camino"

    paradas = sergio_json["paradas"]
    assert [p["orden"] for p in paradas] == [1, 2, 3, 4]
    assert paradas[0] | {"id": 0} == {
        "id": 0,
        "orden": 1,
        "hora": "09:55",
        "cliente": "Ana Ficticia",
        "localidad": "Ciudad Ficticia",
        "estado": "ENTREGADA",
        "estado_texto": "Entregada",
        "pago": "Transferencia",
        "aviso": "PENDIENTE",
        "aviso_texto": "Pendiente",
        "aviso_enviado": None,
        "aviso_pendiente": False,  # ya se entregó: no tiene sentido avisar (HU-13)
        "link_disponible": True,  # se puede copiar el link (se pide aparte, no viene acá)
        "kommo": {
            "estado": "SIN_CLASIFICAR",
            "verificado_en": None,
            "verificado_texto": None,
            "url_lead": None,
        },
        "mensaje_disponible": False,  # ya se entregó: no hay aviso que copiar
        "franja": "entre las 09:30 y las 11:30",
        "reprogramado": False,
        "tipo": "?",
        "tipo_texto": "Sin clasificar",
        "grupo": "SIN_CLASIFICAR",
    }
    avisos = [p["aviso"] for p in paradas]
    assert avisos == ["PENDIENTE", "DESACTIVADO", "SIN_TELEFONO", "PENDIENTE"]
    assert [p["aviso_pendiente"] for p in paradas] == [False, False, False, True]
    assert sergio_json["avisos_pendientes"] == 1
    assert paradas[1]["estado"] == "LLEGANDO"
    assert paradas[2]["pago"] == "Efectivo · cobro sin dato"
    assert paradas[3]["pago"] == "Abonado"
    assert paradas[3]["hora"] is None


def test_otra_fecha_y_el_dia_de_hoy_por_defecto(cliente: TestClient, engine: Engine) -> None:
    with Session(engine) as s:
        crear_ruta(s, date(2026, 11, 18), "Ayer", [{"telefono": "1100000001"}])
        crear_ruta(s, DIA, "Hoy", [{"telefono": "1100000002"}])
        s.commit()
    entrar(cliente)
    por_defecto = cliente.get("/api/panel/tablero").json()
    assert [r["repartidor"] for r in por_defecto["rutas"]] == ["Hoy"]
    ayer = cliente.get("/api/panel/tablero?fecha=2026-11-18").json()
    assert ayer["es_hoy"] is False
    assert [r["repartidor"] for r in ayer["rutas"]] == ["Ayer"]


def test_el_tablero_no_expone_telefonos_ni_direcciones(cliente: TestClient, engine: Engine) -> None:
    with Session(engine) as s:
        crear_ruta(s, DIA, "Sergio", [{"telefono": "1100000001"}])
        s.commit()
    entrar(cliente)
    texto = cliente.get("/api/panel/tablero").text
    assert "1100000001" not in texto
    assert "direccion" not in texto


def test_tiempo_de_respuesta_con_100_paradas(cliente: TestClient, engine: Engine) -> None:
    """RNF-08: el 95 % de las respuestas, en 500 ms o menos, con 100 paradas por día."""
    with Session(engine) as s:
        for nombre in ("Ruta A", "Ruta B"):
            crear_ruta(
                s, DIA, nombre, [{"telefono": f"11{i:08d}"} for i in range(50)], salida=hora(9, 0)
            )
        s.commit()
    entrar(cliente)
    tiempos = []
    for _ in range(40):
        inicio = time.perf_counter()
        r = cliente.get("/api/panel/tablero")
        tiempos.append(time.perf_counter() - inicio)
        assert r.status_code == 200
    assert sum(len(x["paradas"]) for x in r.json()["rutas"]) == 100
    p95 = statistics.quantiles(tiempos, n=20)[-1]
    assert p95 <= 0.5, f"p95 = {p95:.3f} s"


def test_aviso_cuando_la_numeracion_tiene_huecos(cliente: TestClient, engine: Engine) -> None:
    """La hoja trae un trámite con orden 1 que no se carga: el tablero lo avisa."""
    with Session(engine) as s:
        ruta = crear_ruta(s, DIA, "Sergio", [{"telefono": f"11{i:08d}"} for i in range(1, 5)])
        crear_ruta(s, DIA, "Bruno", [{"telefono": "1100000009"}])
        s.flush()
        for p in s.query(Parada).filter_by(ruta_id=ruta.id).order_by(Parada.orden.desc()):
            p.orden += 1  # quedan 2, 3, 4, 5: falta el 1
            s.flush()
        s.commit()
    entrar(cliente)
    rutas = {r["repartidor"]: r for r in cliente.get("/api/panel/tablero").json()["rutas"]}
    assert rutas["Sergio"]["ordenes_faltantes"] == [1]
    assert rutas["Sergio"]["aviso_ordenes"] == "Falta el orden 1 en la hoja: no es un pedido"
    assert rutas["Bruno"]["ordenes_faltantes"] == []
    assert rutas["Bruno"]["aviso_ordenes"] is None


# --- HU-07: cerrar la ruta en tanda (CU-12) ---------------------------------------------


def ruta_con_abiertas(engine: Engine, cantidad: int = 5, *, salida: bool = True) -> int:
    """Una ruta ficticia con paradas en efectivo; ya salió salvo que se pida lo contrario."""
    with Session(engine) as s:
        ruta = crear_ruta(
            s,
            DIA,
            "Repartidor Ficticio",
            [{"pago": FormaPago.EFECTIVO, "cobro": Cobro.SIN_DATO} for _ in range(cantidad)],
            salida=hora(9, 30),
        )
        ruta_id = ruta.id
        if salida:
            salir_ruta(s, ruta_id, OrigenEvento.PANEL, AHORA)
        s.commit()
    return ruta_id


def test_cerrar_la_ruta_con_5_abiertas_las_deja_entregadas_y_la_ruta_cerrada(
    cliente: TestClient, engine: Engine
) -> None:
    ruta_id = ruta_con_abiertas(engine, 5)
    entrar(cliente)
    antes = cliente.get("/api/panel/tablero").json()["rutas"][0]
    assert antes["abiertas"] == 5

    r = cliente.post(f"/api/panel/tablero/rutas/{ruta_id}/cerrar", headers=csrf_tablero(cliente))

    assert r.status_code == 200
    assert r.json() == {"cerradas": 5}
    despues = cliente.get("/api/panel/tablero").json()["rutas"][0]
    assert despues["estado"] == "CERRADA"
    assert despues["abiertas"] == 0
    assert despues["resumen"] == "5 entregadas"
    assert {p["estado"] for p in despues["paradas"]} == {"ENTREGADA"}
    assert {p["pago"] for p in despues["paradas"]} == {"Efectivo · cobro sin dato"}


def test_cerrar_la_ruta_registra_eventos_del_panel_con_el_usuario(
    cliente: TestClient, engine: Engine
) -> None:
    ruta_id = ruta_con_abiertas(engine, 3)
    entrar(cliente)
    cliente.post(f"/api/panel/tablero/rutas/{ruta_id}/cerrar", headers=csrf_tablero(cliente))
    with Session(engine) as s:
        usuario = s.scalars(select(Usuario).where(Usuario.username == "maria")).one()
        entregas = s.scalars(
            select(Evento).where(Evento.estado_nuevo == EstadoParada.ENTREGADA)
        ).all()
        assert len(entregas) == 3
        assert {(e.origen, e.usuario_id) for e in entregas} == {(OrigenEvento.PANEL, usuario.id)}
        assert {p.cobro for p in s.scalars(select(Parada)).all()} == {Cobro.SIN_DATO}


def test_cerrar_la_ruta_solo_toca_las_abiertas(cliente: TestClient, engine: Engine) -> None:
    ruta_id = ruta_con_abiertas(engine, 3)
    with Session(engine) as s:
        primera = s.scalars(select(Parada).where(Parada.orden == 1)).one().id
        cambiar_estado(
            s,
            primera,
            EstadoParada.NO_ENTREGADA,
            OrigenEvento.PANEL,
            AHORA,
            motivo=MotivoNoEntrega.NO_HABIA_NADIE,
        )
        s.commit()
    entrar(cliente)
    r = cliente.post(f"/api/panel/tablero/rutas/{ruta_id}/cerrar", headers=csrf_tablero(cliente))
    assert r.json() == {"cerradas": 2}
    paradas = cliente.get("/api/panel/tablero").json()["rutas"][0]["paradas"]
    assert [p["estado"] for p in paradas] == ["NO_ENTREGADA", "ENTREGADA", "ENTREGADA"]


def test_cerrar_dos_veces_la_segunda_da_409_y_no_cambia_nada(
    cliente: TestClient, engine: Engine
) -> None:
    ruta_id = ruta_con_abiertas(engine, 2)
    entrar(cliente)
    headers = csrf_tablero(cliente)
    url = f"/api/panel/tablero/rutas/{ruta_id}/cerrar"
    assert cliente.post(url, headers=headers).status_code == 200
    with Session(engine) as s:
        antes = len(s.scalars(select(Evento)).all())
    assert cliente.post(url, headers=headers).status_code == 409
    with Session(engine) as s:
        assert len(s.scalars(select(Evento)).all()) == antes


def test_cerrar_una_ruta_que_no_salio_da_409(cliente: TestClient, engine: Engine) -> None:
    ruta_id = ruta_con_abiertas(engine, 2, salida=False)
    entrar(cliente)
    r = cliente.post(f"/api/panel/tablero/rutas/{ruta_id}/cerrar", headers=csrf_tablero(cliente))
    assert r.status_code == 409
    assert cliente.get("/api/panel/tablero").json()["rutas"][0]["estado"] == "PROGRAMADA"


def test_cerrar_la_ruta_exige_sesion_y_proteccion_csrf(cliente: TestClient, engine: Engine) -> None:
    ruta_id = ruta_con_abiertas(engine, 2)
    url = f"/api/panel/tablero/rutas/{ruta_id}/cerrar"
    assert cliente.post(url).status_code == 401
    entrar(cliente)
    assert cliente.post(url).status_code == 403
    assert cliente.get("/api/panel/tablero").json()["rutas"][0]["estado"] == "EN_CAMINO"


def test_cerrar_una_ruta_inexistente_da_404(cliente: TestClient) -> None:
    entrar(cliente)
    r = cliente.post("/api/panel/tablero/rutas/999/cerrar", headers=csrf_tablero(cliente))
    assert r.status_code == 404


def test_la_pantalla_ofrece_marcar_el_resto_como_entregado(cliente: TestClient) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert "Marcar el resto como entregado" in pagina
    assert "/cerrar" in pagina


# --- Link del repartidor desde el tablero (RF-15, CU-06) ------------------------------------


def _ruta_simple(engine: Engine, fecha: date = DIA, repartidor: str = "Repartidor Ficticio") -> int:
    with Session(engine) as s:
        ruta = crear_ruta(s, fecha, repartidor, [{}, {}])
        s.commit()
        return ruta.id


def test_el_tablero_dice_si_la_ruta_tiene_link_sin_mostrar_el_token(
    cliente: TestClient, engine: Engine
) -> None:
    entrar(cliente)
    ruta_id = _ruta_simple(engine)
    ruta = cliente.get("/api/panel/tablero").json()["rutas"][0]
    assert ruta["link"] == {"activo": False, "creado": None, "se_puede_crear": True}

    cabecera = csrf_tablero(cliente)
    creado = cliente.post(f"/api/rutas/{ruta_id}/link-repartidor", headers=cabecera, json={}).json()
    token = creado["url"].rsplit("/", 1)[1]
    r = cliente.get("/api/panel/tablero")
    assert r.json()["rutas"][0]["link"] == {
        "activo": True,
        "creado": "09:30",
        "se_puede_crear": True,
    }
    assert token not in r.text  # el token solo viaja cuando se pide el link


def test_link_anulado_deja_de_figurar_como_activo(cliente: TestClient, engine: Engine) -> None:
    entrar(cliente)
    ruta_id = _ruta_simple(engine)
    cabecera = csrf_tablero(cliente)
    cliente.post(f"/api/rutas/{ruta_id}/link-repartidor", headers=cabecera, json={})
    r = cliente.post(f"/api/rutas/{ruta_id}/link-repartidor/anular", headers=cabecera)
    assert r.status_code == 200
    assert cliente.get("/api/panel/tablero").json()["rutas"][0]["link"]["activo"] is False


def test_en_un_dia_que_ya_paso_no_se_ofrece_crear_link(cliente: TestClient, engine: Engine) -> None:
    entrar(cliente)
    _ruta_simple(engine, fecha=date(2026, 11, 18))
    ruta = cliente.get("/api/panel/tablero?fecha=2026-11-18").json()["rutas"][0]
    assert ruta["link"] == {"activo": False, "creado": None, "se_puede_crear": False}
    _ruta_simple(engine, fecha=date(2026, 11, 20))  # mañana sí se puede (sirve hasta mañana)
    ruta = cliente.get("/api/panel/tablero?fecha=2026-11-20").json()["rutas"][0]
    assert ruta["link"]["se_puede_crear"] is True


def test_link_desde_el_panel_exige_sesion_y_proteccion_csrf(
    cliente: TestClient, engine: Engine
) -> None:
    ruta_id = _ruta_simple(engine)
    url = f"/api/rutas/{ruta_id}/link-repartidor"
    assert cliente.get(url).status_code == 401
    assert cliente.post(url, json={}).status_code == 401
    assert cliente.post(url + "/anular").status_code == 401
    entrar(cliente)
    assert cliente.post(url, json={}).status_code == 403  # falta X-CSRF-Token
    assert cliente.post(url + "/anular").status_code == 403
    cabecera = csrf_tablero(cliente)
    assert cliente.post(url, headers=cabecera, json={}).status_code == 201
    assert cliente.get(url).status_code == 200  # leer no cambia nada: no pide CSRF


def test_la_pantalla_ofrece_crear_copiar_mandar_y_anular_el_link(cliente: TestClient) -> None:
    entrar(cliente)
    texto = cliente.get("/tablero").text
    for frase in (
        "Crear link para",
        "Mandar por WhatsApp",
        "Copiar link",
        "Hacer uno nuevo",
        "Anular link",
        "Ver el link para copiar o mandar",
        "solo para esta ruta",
        "El que ya le mandaste deja de funcionar",
    ):
        assert frase in texto, frase
    assert "/link-repartidor/anular" in texto


# --- Tipo de cliente en el tablero (insignia, filtro y aviso) ------------------------------


def _ruta_con_tipos(engine: Engine) -> int:
    from seguimiento.dominio.tipo_cliente import TipoCliente as T

    with Session(engine) as s:
        ruta = crear_ruta(
            s, DIA, "Sergio", [{"telefono": "1100000001"} for _ in range(5)], salida=hora(9, 0)
        )
        paradas = s.query(Parada).filter_by(ruta_id=ruta.id).order_by(Parada.orden).all()
        tipos = [T.PARTICULAR, T.CONSUMIDOR_FINAL, T.MAYORISTA, None, None]
        for parada, tipo in zip(paradas, tipos, strict=True):
            parada.tipo_cliente = tipo
        paradas[4].estado = EstadoParada.QUITADA  # una quitada no cuenta como sin clasificar
        s.commit()
        return ruta.id


def test_el_tablero_trae_tipo_grupo_y_cuantas_paradas_faltan_clasificar(
    cliente: TestClient, engine: Engine
) -> None:
    _ruta_con_tipos(engine)
    entrar(cliente)
    datos = cliente.get("/api/panel/tablero?fecha=2026-11-19").json()
    paradas = datos["rutas"][0]["paradas"]
    assert [p["tipo"] for p in paradas] == ["P", "C", "M", "?", "?"]
    assert [p["grupo"] for p in paradas] == [
        "AUTOMATICO",
        "AUTOMATICO",
        "MANUAL",
        "SIN_CLASIFICAR",
        "SIN_CLASIFICAR",
    ]
    assert paradas[2]["tipo_texto"] == "Mayorista"
    assert paradas[3]["tipo_texto"] == "Sin clasificar"
    assert datos["rutas"][0]["sin_clasificar"] == 1
    assert datos["sin_clasificar"] == 1
    assert datos["resumen_dia"]["total"] == 4
    assert datos["resumen_dia"]["kommo_total"] == 2
    assert [p["kommo"]["estado"] for p in paradas[:4]] == [
        "PENDIENTE",
        "PENDIENTE",
        "NO_APLICA",
        "SIN_CLASIFICAR",
    ]
    assert datos["aviso_sin_clasificar"].startswith("1 parada sin clasificar")


def test_sin_paradas_sin_clasificar_no_hay_aviso(cliente: TestClient, engine: Engine) -> None:
    with Session(engine) as s:
        crear_ruta(s, DIA, "Sergio", [{"telefono": "1100000001"}])
        s.query(Parada).update({"tipo_cliente": "P"})
        s.commit()
    entrar(cliente)
    datos = cliente.get("/api/panel/tablero?fecha=2026-11-19").json()
    assert datos["sin_clasificar"] == 0
    assert datos["aviso_sin_clasificar"] is None


def test_el_tipo_no_llega_a_la_pagina_del_cliente_ni_a_la_del_repartidor() -> None:
    from seguimiento.dominio import seguimiento, vista_repartidor

    for modulo in (seguimiento, vista_repartidor):
        fuente = open(modulo.__file__, encoding="utf-8").read()  # noqa: SIM115
        assert "tipo_cliente" not in fuente, modulo.__name__


def test_la_pantalla_ofrece_insignia_filtro_y_aviso_de_sin_clasificar(
    cliente: TestClient,
) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    for frase in (
        'id="grupo"',
        "Aviso automático (P y C)",
        "Aviso a mano (M y R)",
        "Sin clasificar",
        'id="aviso-tipo"',
        "Ver cuáles",
        "celdaTipo",
        "'Tipo'",
        "Ninguna parada de esta ruta está en el grupo elegido.",
    ):
        assert frase in pagina, frase


# --- UX-01: claridad del panel -------------------------------------------------------------


def test_los_botones_dicen_que_hacen_y_se_distinguen(cliente: TestClient) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert "Marcar que salió la ruta" in pagina
    assert "Marcar el resto como entregado" in pagina
    # La acción masiva se ve distinta de la principal y avisa qué hace.
    assert "button.primario" in pagina and "button.cuidado" in pagina
    assert "Pasa las" in pagina and "paradas abiertas a Entregada y cierra la ruta" in pagina


def test_la_pantalla_avisa_cuando_no_se_mira_hoy(cliente: TestClient) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert 'id="aviso-fecha"' in pagina
    assert "que no es hoy" in pagina
    assert "ATENCIÓN: estás viendo el" in pagina  # también en la confirmación de cada acción
    assert pagina.count("confirmar(") >= 3  # definición + salida + cierre


def test_la_recarga_automatica_no_redibuja_si_nada_cambio(cliente: TestClient) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert "firma === ultimaFirma" in pagina
    assert "dataset.clave" in pagina  # y el foco vuelve al mismo botón si hubo cambios
    # El estado del link del repartidor también cuenta como "cambio": si no, no se vería.
    assert "[...linksVisibles]" in pagina and "[...mensajesLink]" in pagina


def test_los_mensajes_van_en_un_solo_lugar_y_dicen_que_hacer(cliente: TestClient) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert 'id="mensaje"' in pagina and 'id="mensaje-cerrar"' in pagina
    for viejo in ("aviso-salida", "aviso-cierre", "resultado-cierre", "aviso-whatsapp"):
        assert viejo not in pagina
    assert "Revisá el estado antes de reintentar" not in pagina
    assert "Actualizar ahora" in pagina and "Reintentar" in pagina
    assert "puede estar" in pagina and "desactualizado" in pagina


def test_la_pantalla_muestra_que_esta_cargando_y_no_usa_grises_de_bajo_contraste(
    cliente: TestClient,
) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert "Cargando tablero…" in pagina
    assert "#888" not in pagina  # gris sobre blanco: menos de 4,5:1


def test_la_portada_destaca_el_tablero_y_la_barra_de_alertas_se_entiende(
    cliente: TestClient,
) -> None:
    entrar(cliente)
    portada = cliente.get("/").text
    assert 'class="accion-principal" href="/tablero"' in portada
    assert "Ir al tablero del día" in portada
    for destino in ("/buscar", "/cobros", "/importar"):
        assert f'href="{destino}"' in portada
    assert "ninguna pendiente" in portada and "no se pudo consultar" in portada
    assert 'id="contador-alertas"' in portada


@pytest.mark.skipif(shutil.which("node") is None, reason="falta Node para revisar el JavaScript")
@pytest.mark.parametrize("ruta", ["/", "/tablero"])
def test_el_javascript_de_la_pantalla_no_tiene_errores_de_sintaxis(
    cliente: TestClient, tmp_path: Path, ruta: str
) -> None:
    """El script va dentro de un texto de Python: una comilla o una barra mal puesta lo rompe."""
    entrar(cliente)
    html = cliente.get(ruta).text
    scripts = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
    assert scripts
    for numero, codigo in enumerate(scripts):
        archivo = tmp_path / f"pantalla{numero}.js"
        archivo.write_text(codigo, encoding="utf-8")
        resultado = subprocess.run(
            ["node", "--check", str(archivo)], capture_output=True, text=True, check=False
        )
        assert resultado.returncode == 0, resultado.stderr


# --- UX-01, segunda parte (paquete C) -------------------------------------------------------

_SECCIONES = ("/", "/tablero", "/buscar", "/cobros", "/importar", "/alertas")


@pytest.mark.parametrize("ruta", _SECCIONES)
def test_todas_las_pantallas_del_panel_tienen_la_misma_navegacion(
    cliente: TestClient, ruta: str
) -> None:
    entrar(cliente)
    pagina = cliente.get(ruta).text
    assert '<nav aria-label="Secciones del panel">' in pagina
    for destino in _SECCIONES:
        assert f'<a href="{destino}"' in pagina, destino
    assert 'id="contador-alertas"' in pagina
    assert "aria-current" in pagina  # la sección actual queda marcada
    assert "Volver al panel" not in pagina  # ya no hay una línea de links propia por pantalla


def test_el_estado_de_cada_parada_es_una_etiqueta_con_simbolo(cliente: TestClient) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert "function celdaEstado" in pagina and "'etiqueta e-'" in pagina
    assert "aria-hidden" in pagina  # el símbolo no se lee dos veces con lector de pantalla
    assert "Pago y cobro" in pagina and "Pago / cobro" not in pagina


def test_los_avisos_pendientes_se_manejan_en_un_solo_lugar(cliente: TestClient) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert "dibujarAvisos" not in pagina
    assert "Avisos pendientes" in pagina and "No avisar" in pagina
    assert "Preparar aviso en Kommo" in pagina and "Registrar envío" in pagina


def test_la_tabla_se_lee_en_el_celular(cliente: TestClient) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert "@media (max-width:640px)" in pagina
    assert "content:attr(data-label)" in pagina and "td.dataset.label" in pagina


def test_el_login_tiene_jerarquia_y_no_cambia_el_aviso_de_seguridad(cliente: TestClient) -> None:
    pagina = cliente.get("/login").text
    assert 'class="ingreso"' in pagina and "Panel de seguimiento de entregas" in pagina
    r = cliente.post("/login", data={"usuario": "x", "clave": "y", "csrf": "z"})
    assert r.status_code == 403  # sin la cookie CSRF sigue rechazando igual que antes


# --- Avisos de cambios con la pestaña abierta (notificaciones del navegador) ----------------


def _correr_comparador(cliente: TestClient, tmp_path: Path, programa: str) -> Any:
    """Corre en Node las funciones puras que comparan dos recargas del tablero."""
    entrar(cliente)
    html = cliente.get("/tablero").text
    funciones = re.search(
        r"(function cambiosDelTablero.*?)// Sonido tipo WhatsApp Web", html, flags=re.S
    )
    assert funciones
    archivo = tmp_path / "comparador.js"
    archivo.write_text(funciones.group(1) + programa, encoding="utf-8")
    resultado = subprocess.run(["node", str(archivo)], capture_output=True, text=True, check=True)
    import json

    return json.loads(resultado.stdout)


_ANTES = """
const ruta = (id, estado, paradas) => ({ id, repartidor: 'Prueba ' + id, estado,
  estado_texto: estado, paradas });
const parada = (id, cliente, estado) => ({ id, cliente, estado, estado_texto: 'T-' + estado });
const antes = { fecha: '2026-11-19', rutas: [ruta(1, 'PROGRAMADA', [
  parada(10, 'Cliente Ficticio A', 'PROGRAMADA'), parada(11, 'Cliente Ficticio B', 'PROGRAMADA'),
])] };
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="falta Node para revisar el JavaScript")
def test_los_cambios_entre_recargas_se_juntan_en_una_lista(
    cliente: TestClient, tmp_path: Path
) -> None:
    programa = (
        _ANTES
        + """
const ahora = { fecha: '2026-11-19', rutas: [
  ruta(1, 'EN_CAMINO', [parada(10, 'Cliente Ficticio A', 'ENTREGADA'),
    parada(11, 'Cliente Ficticio B', 'PROGRAMADA'),
    parada(12, 'Cliente Ficticio C', 'PROGRAMADA')]),
  ruta(2, 'PROGRAMADA', [parada(20, 'Cliente Ficticio D', 'PROGRAMADA')]),
] };
console.log(JSON.stringify({
  cambios: cambiosDelTablero(antes, ahora),
  igual: cambiosDelTablero(antes, antes),
  primera: cambiosDelTablero(null, ahora),
  otraFecha: cambiosDelTablero(antes, { ...ahora, fecha: '2026-11-20' }),
}));
"""
    )
    r = _correr_comparador(cliente, tmp_path, programa)
    assert r["cambios"] == [
        "Ruta Prueba 1: EN_CAMINO",
        "Cliente Ficticio A: T-ENTREGADA",
        "Cliente Ficticio C: parada nueva",
        "Ruta nueva: Prueba 2",  # una ruta nueva es UN aviso, no uno por parada
    ]
    # Sin cambios, en la primera carga o al cambiar de fecha no se avisa nada.
    assert r["igual"] == r["primera"] == r["otraFecha"] == []


@pytest.mark.skipif(shutil.which("node") is None, reason="falta Node para revisar el JavaScript")
def test_muchos_cambios_van_en_una_sola_notificacion_corta(
    cliente: TestClient, tmp_path: Path
) -> None:
    programa = """
const lista = ['a', 'b', 'c', 'd', 'e', 'f'];
console.log(JSON.stringify([textoNotificacion(['a']), textoNotificacion(lista)]));
"""
    uno, varios = _correr_comparador(cliente, tmp_path, programa)
    assert uno == {"titulo": "Tablero: 1 cambio", "cuerpo": "a"}
    assert varios == {"titulo": "Tablero: 6 cambios", "cuerpo": "a\nb\nc\nd\ny 2 más"}


def test_el_boton_activa_el_sonido_y_no_suena_si_se_esta_mirando(
    cliente: TestClient,
) -> None:
    entrar(cliente)
    pagina = cliente.get("/tablero").text
    assert 'aria-pressed="false">Activar sonido de avisos</button>' in pagina
    assert "new Contexto()" in pagina  # el sonido se arma en el navegador, sin archivo
    assert "Notification.requestPermission()" in pagina  # cartelito opcional, al tocar el botón
    assert "tag: 'tablero-cambios'" in pagina  # reemplaza la anterior: no se apilan
    assert "!document.hidden && document.hasFocus()" in pagina
