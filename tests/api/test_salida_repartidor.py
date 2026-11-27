"""HU-04: la primera acción del repartidor inicia la ruta en Postgres."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.api.limite import limitador_publico
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import Cobro, EstadoParada, EstadoRuta, FormaPago, OrigenEvento
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta
from seguimiento.infra.servicio_links import crear_link_repartidor
from seguimiento.infra.servicio_recorrido import alta_parada, cambiar_estado
from tests.api.test_tablero import AHORA, DIA, entrar
from tests.api.test_tablero import cliente as cliente
from tests.api.test_tablero import ruta_para_salir as ruta_para_salir

pytestmark = pytest.mark.integracion


@pytest.fixture
def link(
    cliente: TestClient, engine: Engine, ruta_para_salir: tuple[int, dict[int, int]]
) -> Iterator[str]:
    ruta_id, _ = ruta_para_salir
    app.dependency_overrides[ahora] = lambda: AHORA
    limitador_publico.reiniciar()
    with Session(engine) as s:
        token = crear_link_repartidor(s, ruta_id, AHORA).link.token
        s.commit()
    yield token
    limitador_publico.reiniciar()


@pytest.mark.parametrize("estado", ["ENTREGADA", "NO_ENTREGADA"])
def test_primera_accion_inicia_la_ruta_antes_de_aplicarse(
    cliente: TestClient,
    engine: Engine,
    ruta_para_salir: tuple[int, dict[int, int]],
    link: str,
    estado: str,
) -> None:
    _, paradas = ruta_para_salir
    url = f"/api/repartidor/{link}/paradas/{paradas[2]}/estado"
    cuerpo = {"estado": estado, "id_accion": str(uuid4())}
    if estado == "NO_ENTREGADA":
        cuerpo["motivo"] = "NO_HABIA_NADIE"

    assert cliente.post(url, json=cuerpo).status_code == 200
    assert cliente.post(url, json=cuerpo).json()["repetida"] is True

    entrar(cliente)
    ruta = cliente.get("/api/panel/tablero").json()["rutas"][0]
    assert ruta["estado"] == "EN_CAMINO"
    assert ruta["salida_automatica"] is True
    assert [(p["orden"], p["estado"]) for p in ruta["paradas"]] == [(2, estado), (4, "LLEGANDO")]
    with Session(engine) as s:
        eventos = s.scalars(select(Evento).order_by(Evento.id)).all()
        assert [(e.parada_id, e.estado_nuevo.value, e.origen.value) for e in eventos[2:]] == [
            (paradas[2], "EN_CAMINO", "AUTOMATICO"),
            (paradas[4], "EN_CAMINO", "AUTOMATICO"),
            (paradas[2], "LLEGANDO", "AUTOMATICO"),
            (paradas[2], estado, "REPARTIDOR"),
            (paradas[4], "LLEGANDO", "AUTOMATICO"),
        ]


def test_una_accion_rechazada_no_deja_la_ruta_salida(
    cliente: TestClient, engine: Engine, ruta_para_salir: tuple[int, dict[int, int]], link: str
) -> None:
    _, paradas = ruta_para_salir
    with Session(engine) as s:
        cambiar_estado(s, paradas[2], EstadoParada.QUITADA, OrigenEvento.IMPORTACION, AHORA)
        s.commit()

    url = f"/api/repartidor/{link}/paradas/{paradas[2]}/estado"
    assert cliente.post(url, json={"estado": "ENTREGADA"}).status_code == 409
    entrar(cliente)
    ruta = cliente.get("/api/panel/tablero").json()["rutas"][0]
    assert ruta["estado"] == "PROGRAMADA"
    assert ruta["salida_automatica"] is False
    assert [p["estado"] for p in ruta["paradas"]] == ["QUITADA", "PROGRAMADA"]
    with Session(engine) as s:
        assert len(s.scalars(select(Evento)).all()) == 3


def test_entrega_en_efectivo_exige_y_guarda_el_cobro(
    cliente: TestClient, engine: Engine, ruta_para_salir: tuple[int, dict[int, int]], link: str
) -> None:
    ruta_id, paradas = ruta_para_salir
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[2])
        parada.forma_pago = FormaPago.EFECTIVO
        parada.cobro = Cobro.SIN_DATO
        s.commit()

    url = f"/api/repartidor/{link}/paradas/{paradas[2]}/estado"
    assert cliente.post(url, json={"estado": "ENTREGADA"}).status_code == 422
    with Session(engine) as s:
        assert s.get_one(Ruta, ruta_id).estado is EstadoRuta.PROGRAMADA

    assert cliente.post(url, json={"estado": "ENTREGADA", "cobrado": False}).status_code == 200
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[2])
        assert (parada.estado, parada.cobro) == (EstadoParada.ENTREGADA, Cobro.NO)


def test_motivo_otro_exige_nota_y_la_guarda_fuera_del_evento(
    cliente: TestClient, engine: Engine, ruta_para_salir: tuple[int, dict[int, int]], link: str
) -> None:
    ruta_id, paradas = ruta_para_salir
    url = f"/api/repartidor/{link}/paradas/{paradas[2]}/estado"
    cuerpo = {"estado": "NO_ENTREGADA", "motivo": "OTRO"}
    assert cliente.post(url, json={**cuerpo, "nota": " "}).status_code == 422
    with Session(engine) as s:
        assert s.get_one(Ruta, ruta_id).estado is EstadoRuta.PROGRAMADA

    assert cliente.post(url, json={**cuerpo, "nota": "Acceso bloqueado"}).status_code == 200
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[2])
        assert parada.estado is EstadoParada.NO_ENTREGADA
        assert parada.nota_no_entrega == "Acceso bloqueado"
        assert parada.eventos[-1].datos == {}


def test_el_link_no_permite_cambiar_paradas_de_otra_ruta(
    cliente: TestClient, engine: Engine, ruta_para_salir: tuple[int, dict[int, int]], link: str
) -> None:
    _, paradas = ruta_para_salir
    with Session(engine) as s:
        ruta = Ruta(fecha=DIA, repartidor="Otro Repartidor Ficticio")
        pedido = Pedido(comprobante="FB9999-00000001")
        s.add_all([ruta, pedido])
        s.flush()
        otra_parada = alta_parada(s, ruta.id, pedido.id, 1, AHORA).id
        s.commit()

    cuerpo = {"estado": "ENTREGADA"}
    ajena = cliente.post(f"/api/repartidor/{link}/paradas/{otra_parada}/estado", json=cuerpo)
    invalido = cliente.post(
        f"/api/repartidor/{uuid4().hex}/paradas/{paradas[2]}/estado", json=cuerpo
    )
    assert ajena.status_code == invalido.status_code == 404
    assert ajena.json() == invalido.json() == {"detail": "Link no disponible"}
    with Session(engine) as s:
        assert len(s.scalars(select(Evento)).all()) == 3
