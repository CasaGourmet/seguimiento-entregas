"""TT-10: API de cambio de estado y historial, contra Postgres real."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import exigir_sesion_api
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import OrigenEvento
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Evento, Pedido, Ruta, Usuario
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_recorrido import alta_parada, salir_ruta

pytestmark = pytest.mark.integracion

INICIO = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)  # 12:00 ART del día de la ruta


@pytest.fixture
def reloj() -> dict[str, datetime]:
    return {"ahora": INICIO + timedelta(minutes=20)}


@pytest.fixture
def cliente(engine: Engine, reloj: dict[str, datetime]) -> Iterator[TestClient]:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    # La sesión del panel se prueba en test_acceso.py; acá se la da por iniciada.
    with Session(engine) as s:
        persona = crear_usuario(s, "operadora", "clave-ficticia-1")
        s.commit()
        persona_id = persona.id
    app.dependency_overrides[get_session] = sesion
    app.dependency_overrides[ahora] = lambda: reloj["ahora"]
    app.dependency_overrides[exigir_sesion_api] = lambda: Usuario(
        id=persona_id, username="operadora"
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def paradas(engine: Engine) -> list[int]:
    """Ruta en camino con 3 paradas: la 1 está LLEGANDO."""
    with Session(engine) as s:
        ruta = Ruta(fecha=date(2026, 11, 24), repartidor="Repartidor Uno")
        s.add(ruta)
        s.flush()
        ids = []
        for orden in (1, 2, 3):
            pedido = Pedido(comprobante=f"FA9999-0000000{orden}", nombre="Cliente Ficticio")
            s.add(pedido)
            s.flush()
            ids.append(alta_parada(s, ruta.id, pedido.id, orden, INICIO).id)
        salir_ruta(s, ruta.id, OrigenEvento.PANEL, INICIO + timedelta(minutes=5))
        s.commit()
        return ids


def _cuerpo(estado: str, origen: str = "PANEL", **extra: object) -> dict[str, object]:
    return {"estado": estado, "origen": origen, **extra}


def _eventos(engine: Engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(Evento)) or 0


def test_entregar_mueve_la_parada_y_pasa_la_siguiente_a_llegando(
    cliente: TestClient, paradas: list[int]
) -> None:
    r = cliente.post(f"/api/panel/paradas/{paradas[0]}/estado", json=_cuerpo("ENTREGADA"))
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["estado"] == "ENTREGADA"
    assert cuerpo["repetida"] is False
    assert [(c["parada_id"], c["estado_nuevo"]) for c in cuerpo["cambios"]] == [
        (paradas[0], "ENTREGADA"),
        (paradas[1], "LLEGANDO"),
    ]


def test_no_entregada_guarda_el_motivo_en_el_historial(
    cliente: TestClient, paradas: list[int]
) -> None:
    r = cliente.post(
        f"/api/panel/paradas/{paradas[0]}/estado",
        json=_cuerpo("NO_ENTREGADA", motivo="NO_HABIA_NADIE"),
    )
    assert r.status_code == 200
    historial = cliente.get(f"/api/panel/paradas/{paradas[0]}/historial").json()
    assert [(e["estado_nuevo"], e["motivo"]) for e in historial][-1] == (
        "NO_ENTREGADA",
        "NO_HABIA_NADIE",
    )


@pytest.mark.parametrize(
    "cuerpo",
    [
        _cuerpo("NO_ENTREGADA"),  # falta el motivo
        _cuerpo("ENTREGADA", motivo="OTRO"),  # motivo que no corresponde
        _cuerpo("ENTREGADA", origen="AUTOMATICO"),  # origen que no es de una persona
        _cuerpo("ENTREGADA", ocurrido_en="2026-11-24T12:00:00"),  # hora sin zona horaria
        _cuerpo("VOLANDO"),
    ],
)
def test_datos_mal_formados_dan_422(
    cliente: TestClient, paradas: list[int], cuerpo: dict[str, object]
) -> None:
    assert cliente.post(f"/api/panel/paradas/{paradas[0]}/estado", json=cuerpo).status_code == 422


def test_transicion_invalida_da_409_y_no_escribe(
    cliente: TestClient, paradas: list[int], engine: Engine
) -> None:
    antes = _eventos(engine)
    r = cliente.post(f"/api/panel/paradas/{paradas[0]}/estado", json=_cuerpo("LLEGANDO", "PANEL"))
    assert r.status_code == 409
    assert "no permitida" in r.json()["detail"]
    assert _eventos(engine) == antes


def test_parada_inexistente_da_404(cliente: TestClient) -> None:
    assert (
        cliente.post("/api/panel/paradas/999/estado", json=_cuerpo("ENTREGADA")).status_code == 404
    )
    assert cliente.get("/api/panel/paradas/999/historial").status_code == 404


def test_el_reenvio_con_la_misma_clave_no_duplica(
    cliente: TestClient, paradas: list[int], engine: Engine
) -> None:
    cuerpo = _cuerpo("ENTREGADA", id_accion=str(uuid4()))
    primera = cliente.post(f"/api/panel/paradas/{paradas[0]}/estado", json=cuerpo)
    antes = _eventos(engine)
    segunda = cliente.post(f"/api/panel/paradas/{paradas[0]}/estado", json=cuerpo)
    assert (primera.status_code, segunda.status_code) == (200, 200)
    assert segunda.json()["repetida"] is True
    assert segunda.json()["estado"] == "ENTREGADA"
    assert segunda.json()["cambios"] == []
    assert _eventos(engine) == antes


def test_deshacer_a_tiempo_vuelve_a_en_camino(
    cliente: TestClient, paradas: list[int], reloj: dict[str, datetime]
) -> None:
    celular = INICIO + timedelta(minutes=20)
    cliente.post(
        f"/api/panel/paradas/{paradas[0]}/estado",
        json=_cuerpo("ENTREGADA", ocurrido_en=celular.isoformat()),
    )
    # Sin señal: llega 10 minutos después, pero en el celular pasaron 90 segundos.
    reloj["ahora"] = celular + timedelta(minutes=10)
    r = cliente.post(
        f"/api/panel/paradas/{paradas[0]}/estado",
        json=_cuerpo("EN_CAMINO", ocurrido_en=(celular + timedelta(seconds=90)).isoformat()),
    )
    assert r.status_code == 200
    assert r.json()["estado"] == "LLEGANDO"  # RN-12(c): vuelve a ser la próxima parada


def test_el_panel_corrige_sin_motivo_ni_ventana(
    cliente: TestClient, paradas: list[int], reloj: dict[str, datetime]
) -> None:
    cliente.post(f"/api/panel/paradas/{paradas[0]}/estado", json=_cuerpo("ENTREGADA"))
    reloj["ahora"] = INICIO + timedelta(hours=3)
    r = cliente.post(f"/api/panel/paradas/{paradas[0]}/estado", json=_cuerpo("EN_CAMINO", "PANEL"))
    assert r.status_code == 200


def test_historial_completo_en_orden(cliente: TestClient, paradas: list[int]) -> None:
    cliente.post(f"/api/panel/paradas/{paradas[0]}/estado", json=_cuerpo("ENTREGADA"))
    historial = cliente.get(f"/api/panel/paradas/{paradas[0]}/historial").json()
    assert [(e["estado_anterior"], e["estado_nuevo"], e["origen"]) for e in historial] == [
        (None, "PROGRAMADA", "IMPORTACION"),
        ("PROGRAMADA", "EN_CAMINO", "PANEL"),
        ("EN_CAMINO", "LLEGANDO", "AUTOMATICO"),
        ("LLEGANDO", "ENTREGADA", "PANEL"),
    ]


def test_el_panel_fija_origen_y_usuario_aunque_el_cuerpo_diga_otra_cosa(
    cliente: TestClient, paradas: list[int], engine: Engine
) -> None:
    r = cliente.post(
        f"/api/panel/paradas/{paradas[0]}/estado", json=_cuerpo("ENTREGADA", usuario_id=999)
    )
    assert r.status_code == 200
    with Session(engine) as s:
        ultimo = s.scalars(
            select(Evento).where(Evento.parada_id == paradas[0]).order_by(Evento.id.desc())
        ).first()
        assert ultimo is not None
        quien = s.scalars(select(Usuario).where(Usuario.username == "operadora")).one()
        assert (ultimo.origen, ultimo.usuario_id) == (OrigenEvento.PANEL, quien.id)
