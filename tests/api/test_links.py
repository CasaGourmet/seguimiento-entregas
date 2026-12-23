"""HU-06: API del link del repartidor, contra Postgres real."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from seguimiento.api.acceso import exigir_sesion_api
from seguimiento.api.limite import limitador_publico
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import EstadoParada
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Parada, Pedido, Ruta, Usuario

pytestmark = pytest.mark.integracion

MEDIODIA = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)  # 12:00 ART del día de la ruta


@pytest.fixture
def reloj() -> dict[str, datetime]:
    return {"ahora": MEDIODIA}


@pytest.fixture
def cliente(
    engine: Engine, reloj: dict[str, datetime], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    monkeypatch.setenv("BASE_PUBLICA", "https://seguimiento.ejemplo.test")
    from seguimiento.infra import config

    config.get_settings.cache_clear()
    limitador_publico.reiniciar()
    app.dependency_overrides[get_session] = sesion
    app.dependency_overrides[ahora] = lambda: reloj["ahora"]
    # La sesión del panel se prueba en test_acceso.py; acá se la da por iniciada.
    app.dependency_overrides[exigir_sesion_api] = lambda: Usuario(id=1, username="operadora")
    yield TestClient(app)
    app.dependency_overrides.clear()
    config.get_settings.cache_clear()


@pytest.fixture
def ruta_id(engine: Engine) -> int:
    """Ruta del 24/11 con 3 paradas: una QUITADA no cuenta como entrega."""
    with Session(engine) as s:
        ruta = Ruta(fecha=date(2026, 11, 24), repartidor="Repartidor Uno")
        s.add(ruta)
        s.flush()
        for orden, estado in enumerate(
            (EstadoParada.PROGRAMADA, EstadoParada.PROGRAMADA, EstadoParada.QUITADA), start=1
        ):
            pedido = Pedido(comprobante=f"FA9999-0000000{orden}", nombre="Cliente Ficticio")
            s.add(pedido)
            s.flush()
            s.add(Parada(ruta_id=ruta.id, pedido_id=pedido.id, orden=orden, estado=estado))
        s.commit()
        return ruta.id


def _generar(cliente: TestClient, ruta_id: int, **cuerpo: object):
    return cliente.post(f"/api/rutas/{ruta_id}/link-repartidor", json=cuerpo)


def test_genera_el_link_con_url_texto_y_whatsapp(cliente: TestClient, ruta_id: int) -> None:
    r = _generar(cliente, ruta_id)
    assert r.status_code == 201
    datos = r.json()
    assert datos["url"].startswith("https://seguimiento.ejemplo.test/r/")
    token = datos["url"].rsplit("/", 1)[1]
    assert len(token) >= 22
    assert datos["vence_en"] == "2026-11-25T02:59:59Z"
    assert datos["reemplazo"] is False
    assert datos["texto"].startswith("Hola Repartidor Uno, esta es tu ruta de hoy (2 entregas): ")
    assert datos["url"] in datos["texto"]
    wa = urlsplit(datos["whatsapp_url"])
    assert (wa.scheme, wa.netloc, wa.path) == ("https", "wa.me", "/")
    assert parse_qs(wa.query) == {"text": [datos["texto"]]}


def test_si_ya_hay_link_responde_409_y_no_regenera(cliente: TestClient, ruta_id: int) -> None:
    _generar(cliente, ruta_id)
    r = _generar(cliente, ruta_id)
    assert r.status_code == 409
    assert r.json()["detail"]["codigo"] == "LINK_YA_EXISTE"


def test_regenerar_revoca_el_link_anterior_al_instante(
    cliente: TestClient, ruta_id: int, reloj: dict[str, datetime]
) -> None:
    viejo = _generar(cliente, ruta_id).json()["url"].rsplit("/", 1)[1]
    assert cliente.get(f"/api/repartidor/{viejo}/ruta").status_code == 200
    reloj["ahora"] += timedelta(minutes=5)
    r = _generar(cliente, ruta_id, reemplazar=True)
    assert r.status_code == 201
    assert r.json()["reemplazo"] is True
    nuevo = r.json()["url"].rsplit("/", 1)[1]
    assert nuevo != viejo
    assert cliente.get(f"/api/repartidor/{viejo}/ruta").status_code == 404
    assert cliente.get(f"/api/repartidor/{nuevo}/ruta").status_code == 200


def test_ruta_inexistente_y_ruta_de_un_dia_anterior(
    cliente: TestClient, ruta_id: int, reloj: dict[str, datetime]
) -> None:
    assert _generar(cliente, 9999).status_code == 404
    reloj["ahora"] = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
    r = _generar(cliente, ruta_id)
    assert r.status_code == 409
    assert r.json()["detail"]["codigo"] == "RUTA_YA_PASO"


def test_el_link_da_acceso_a_la_ruta(cliente: TestClient, ruta_id: int) -> None:
    token = _generar(cliente, ruta_id).json()["url"].rsplit("/", 1)[1]
    r = cliente.get(f"/api/repartidor/{token}/ruta")
    assert r.status_code == 200
    assert r.json() == {
        "ruta_id": ruta_id,
        "fecha": "2026-11-24",
        "repartidor": "Repartidor Uno",
        "entregas": 2,
    }


def test_inexistente_vencido_y_revocado_responden_exactamente_igual(
    cliente: TestClient, ruta_id: int, reloj: dict[str, datetime]
) -> None:
    token = _generar(cliente, ruta_id).json()["url"].rsplit("/", 1)[1]
    inexistente = cliente.get("/api/repartidor/" + "z" * 22 + "/ruta")
    reloj["ahora"] = datetime(2026, 11, 25, 3, 0, 0, tzinfo=UTC)  # 00:00:00 ART del día siguiente
    vencido = cliente.get(f"/api/repartidor/{token}/ruta")
    reloj["ahora"] = MEDIODIA
    _generar(cliente, ruta_id, reemplazar=True)
    revocado = cliente.get(f"/api/repartidor/{token}/ruta")
    for r in (inexistente, vencido, revocado):
        assert r.status_code == 404
        assert r.json() == inexistente.json()
        assert r.headers["content-type"] == inexistente.headers["content-type"]
        assert token not in r.text


def test_la_61_peticion_en_un_minuto_responde_429(cliente: TestClient) -> None:
    for _ in range(60):
        assert cliente.get("/api/repartidor/" + "z" * 22 + "/ruta").status_code == 404
    assert cliente.get("/api/repartidor/" + "z" * 22 + "/ruta").status_code == 429


# --- Link desde el tablero: ver el vigente, anular y datos para mostrar ---------------------


def test_el_link_trae_repartidor_hora_de_creacion_y_vencimiento(
    cliente: TestClient, ruta_id: int
) -> None:
    datos = _generar(cliente, ruta_id).json()
    assert datos["repartidor"] == "Repartidor Uno"
    assert datos["creado"] == "12:00"  # MEDIODIA en hora argentina
    assert datos["vence"] == "23:59 del 24/11"


def test_ver_el_link_vigente_devuelve_el_mismo_sin_regenerarlo(
    cliente: TestClient, ruta_id: int
) -> None:
    creado = _generar(cliente, ruta_id).json()
    r = cliente.get(f"/api/rutas/{ruta_id}/link-repartidor")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    visto = r.json()
    assert visto["url"] == creado["url"]
    assert visto["texto"] == creado["texto"]
    assert visto["whatsapp_url"] == creado["whatsapp_url"]
    assert visto["reemplazo"] is False
    token = creado["url"].rsplit("/", 1)[1]
    assert cliente.get(f"/api/repartidor/{token}/ruta").status_code == 200  # sigue sirviendo


def test_ver_el_link_sin_link_activo_da_404_sin_link(cliente: TestClient, ruta_id: int) -> None:
    r = cliente.get(f"/api/rutas/{ruta_id}/link-repartidor")
    assert r.status_code == 404
    assert r.json()["detail"]["codigo"] == "SIN_LINK"
    assert cliente.get("/api/rutas/9999/link-repartidor").status_code == 404


def test_ver_el_link_despues_de_regenerar_trae_el_nuevo(
    cliente: TestClient, ruta_id: int, reloj: dict[str, datetime]
) -> None:
    _generar(cliente, ruta_id)
    reloj["ahora"] += timedelta(minutes=3)
    nuevo = _generar(cliente, ruta_id, reemplazar=True).json()
    visto = cliente.get(f"/api/rutas/{ruta_id}/link-repartidor").json()
    assert visto["url"] == nuevo["url"]
    assert visto["creado"] == "12:03"


def test_ver_el_link_de_un_dia_que_ya_paso_da_404(
    cliente: TestClient, ruta_id: int, reloj: dict[str, datetime]
) -> None:
    _generar(cliente, ruta_id)
    reloj["ahora"] = datetime(2026, 11, 25, 3, 0, 0, tzinfo=UTC)  # 00:00 ART del día siguiente
    assert cliente.get(f"/api/rutas/{ruta_id}/link-repartidor").status_code == 404


def test_anular_deja_el_link_sin_efecto_y_se_puede_crear_otro(
    cliente: TestClient, ruta_id: int
) -> None:
    token = _generar(cliente, ruta_id).json()["url"].rsplit("/", 1)[1]
    r = cliente.post(f"/api/rutas/{ruta_id}/link-repartidor/anular")
    assert r.status_code == 200
    assert r.json() == {"anulados": 1}
    assert cliente.get(f"/api/repartidor/{token}/ruta").status_code == 404
    assert cliente.get(f"/api/rutas/{ruta_id}/link-repartidor").status_code == 404
    nuevo = _generar(cliente, ruta_id)  # sin pedir reemplazo: ya no hay ninguno activo
    assert nuevo.status_code == 201
    assert nuevo.json()["reemplazo"] is False


def test_anular_sin_link_activo_da_409_y_ruta_inexistente_404(
    cliente: TestClient, ruta_id: int
) -> None:
    r = cliente.post(f"/api/rutas/{ruta_id}/link-repartidor/anular")
    assert r.status_code == 409
    assert r.json()["detail"]["codigo"] == "SIN_LINK"
    assert cliente.post("/api/rutas/9999/link-repartidor/anular").status_code == 404


def test_anular_una_ruta_no_toca_el_link_de_otra(
    cliente: TestClient, ruta_id: int, engine: Engine
) -> None:
    with Session(engine) as s:
        otra = Ruta(fecha=date(2026, 11, 24), repartidor="Repartidor Dos")
        s.add(otra)
        s.commit()
        otra_id = otra.id
    token_otra = _generar(cliente, otra_id).json()["url"].rsplit("/", 1)[1]
    _generar(cliente, ruta_id)
    assert cliente.post(f"/api/rutas/{ruta_id}/link-repartidor/anular").status_code == 200
    assert cliente.get(f"/api/repartidor/{token_otra}/ruta").status_code == 200
