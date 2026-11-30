"""HU-09: el repartidor registra una entrega (con cobro si es efectivo) desde su link.

Contra Postgres real. La respuesta trae la ruta como la ve el celular, así la pantalla se
pone al día (la siguiente parada pasa a LLEGANDO, RN-12) sin pedirla de nuevo.
"""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.api.limite import limitador_publico
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago, OrigenEvento
from seguimiento.infra.modelos import Evento, Parada
from seguimiento.infra.servicio_links import crear_link_repartidor
from seguimiento.infra.servicio_recorrido import cerrar_ruta_en_tanda, salir_ruta
from tests.api.test_tablero import AHORA, entrar
from tests.api.test_tablero import cliente as cliente
from tests.api.test_tablero import ruta_para_salir as ruta_para_salir

pytestmark = pytest.mark.integracion

Ruta = tuple[int, dict[int, int]]


@pytest.fixture
def en_camino(engine: Engine, ruta_para_salir: Ruta) -> Ruta:
    """Ruta ficticia que ya salió: orden 2 LLEGANDO (transferencia), orden 4 en efectivo."""
    ruta_id, paradas = ruta_para_salir
    with Session(engine) as s:
        efectivo = s.get_one(Parada, paradas[4])
        efectivo.forma_pago = FormaPago.EFECTIVO
        efectivo.cobro = Cobro.SIN_DATO
        salir_ruta(s, ruta_id, OrigenEvento.PANEL, AHORA)
        s.commit()
    return ruta_id, paradas


@pytest.fixture
def link(cliente: TestClient, engine: Engine, ruta_para_salir: Ruta) -> Iterator[str]:
    ruta_id, _ = ruta_para_salir
    app.dependency_overrides[ahora] = lambda: AHORA
    limitador_publico.reiniciar()
    with Session(engine) as s:
        token = crear_link_repartidor(s, ruta_id, AHORA).link.token
        s.commit()
    yield token
    limitador_publico.reiniciar()


def _entregar(cliente: TestClient, link: str, parada_id: int, **extra: Any) -> Any:
    cuerpo = {"estado": "ENTREGADA", "id_accion": str(uuid4()), **extra}
    return cliente.post(f"/api/repartidor/{link}/paradas/{parada_id}/estado", json=cuerpo)


def _por_orden(datos: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {p["orden"]: p for p in datos["paradas"]}


def _eventos(engine: Engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(Evento)) or 0


def test_la_ruta_dice_que_paradas_se_pueden_entregar_y_cuales_son_de_efectivo(
    cliente: TestClient, en_camino: Ruta, link: str
) -> None:
    paradas = _por_orden(cliente.get(f"/api/repartidor/{link}/paradas").json())
    assert (paradas[2]["efectivo"], paradas[2]["puede_entregar"]) == (False, True)
    assert (paradas[4]["efectivo"], paradas[4]["puede_entregar"]) == (True, True)


def test_entrega_sin_efectivo_un_toque_y_la_siguiente_pasa_a_llegando(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    r = _entregar(cliente, link, paradas[2], ocurrido_en="2026-11-19T09:29:00-03:00")

    assert r.status_code == 200
    datos = r.json()
    assert datos["repetida"] is False
    vista = _por_orden(datos)
    assert (vista[2]["estado"], vista[2]["puede_entregar"]) == ("ENTREGADA", False)
    assert vista[4]["estado"] == "LLEGANDO"  # RN-12
    assert datos["llegando_id"] == paradas[4]
    with Session(engine) as s:
        evento = s.scalars(
            select(Evento).where(Evento.parada_id == paradas[2]).order_by(Evento.id.desc())
        ).first()
        assert evento is not None
        assert (evento.estado_nuevo, evento.origen) == (
            EstadoParada.ENTREGADA,
            OrigenEvento.REPARTIDOR,
        )
        assert evento.ocurrido_en is not None  # la hora del celular queda guardada (RN-20)


def test_el_mismo_toque_reenviado_se_registra_una_sola_vez(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    clave = str(uuid4())
    primera = _entregar(cliente, link, paradas[2], id_accion=clave)
    antes = _eventos(engine)
    segunda = _entregar(cliente, link, paradas[2], id_accion=clave)

    assert primera.status_code == segunda.status_code == 200
    assert segunda.json()["repetida"] is True
    assert _por_orden(segunda.json())[2]["estado"] == "ENTREGADA"
    assert _eventos(engine) == antes


def test_efectivo_no_se_cierra_sin_contestar_si_cobro(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    antes = _eventos(engine)
    r = _entregar(cliente, link, paradas[4])
    assert r.status_code == 422
    assert _eventos(engine) == antes
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[4])
        assert (parada.estado, parada.cobro) == (EstadoParada.EN_CAMINO, Cobro.SIN_DATO)


@pytest.mark.parametrize(("cobrado", "cobro"), [(True, "SI"), (False, "NO")])
def test_efectivo_guarda_si_cobro_y_el_panel_lo_muestra(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, cobrado: bool, cobro: str
) -> None:
    _, paradas = en_camino
    r = _entregar(cliente, link, paradas[4], cobrado=cobrado)

    assert r.status_code == 200
    vista = _por_orden(r.json())[4]
    assert (vista["estado"], vista["cobro"], vista["cobrar_efectivo"]) == (
        "ENTREGADA",
        cobro,
        False,
    )
    entrar(cliente)
    tablero = cliente.get("/api/panel/tablero").json()["rutas"][0]
    en_panel = next(p for p in tablero["paradas"] if p["orden"] == 4)
    assert en_panel["estado"] == "ENTREGADA"
    assert en_panel["pago"] == ("Efectivo · cobrado" if cobrado else "Efectivo · no cobrado")


def test_cobro_en_una_parada_que_no_es_de_efectivo_se_rechaza(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    antes = _eventos(engine)
    assert _entregar(cliente, link, paradas[2], cobrado=True).status_code == 422
    assert _eventos(engine) == antes


def test_una_parada_que_ya_cerro_la_oficina_no_se_pisa(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    ruta_id, paradas = en_camino
    with Session(engine) as s:
        cerrar_ruta_en_tanda(s, ruta_id, OrigenEvento.PANEL, AHORA)
        s.commit()
    antes = _eventos(engine)

    r = _entregar(cliente, link, paradas[4], cobrado=True)

    assert r.status_code == 409
    assert _eventos(engine) == antes + 1
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[4])
        assert (parada.estado, parada.cobro) == (EstadoParada.ENTREGADA, Cobro.SIN_DATO)
        assert parada.eventos[-1].datos["accion"] == "ENTREGADA"


def test_una_clave_ya_usada_en_otra_parada_es_un_conflicto(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    clave = str(uuid4())
    assert _entregar(cliente, link, paradas[2], id_accion=clave).status_code == 200
    antes = _eventos(engine)
    assert _entregar(cliente, link, paradas[4], id_accion=clave, cobrado=True).status_code == 409
    assert _eventos(engine) == antes


def test_la_primera_entrega_hace_salir_la_ruta_y_responde_la_ruta(
    cliente: TestClient, ruta_para_salir: Ruta, link: str
) -> None:
    _, paradas = ruta_para_salir
    r = _entregar(cliente, link, paradas[2])
    assert r.status_code == 200
    assert [(p["orden"], p["estado"]) for p in r.json()["paradas"]] == [
        (2, "ENTREGADA"),
        (4, "LLEGANDO"),
    ]
