"""RN-12 bis: "Voy a esta" desde el link del repartidor.

Contra Postgres real. Ruta ficticia de dos paradas (órdenes 2 y 4): al salir, la 2 queda
LLEGANDO. El repartidor toca "Voy a esta" en la 4 y esa pasa a ser la próxima; el panel y la
página del cliente lo ven sin hacer nada más.
"""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import EstadoParada, OrigenEvento
from seguimiento.infra.modelos import Evento, Parada
from seguimiento.infra.servicio_recorrido import cambiar_estado
from seguimiento.infra.servicio_seguimiento import link_de_seguimiento, seguimiento_por_token
from tests.api.test_entrega_repartidor import _eventos, _por_orden
from tests.api.test_entrega_repartidor import en_camino as en_camino
from tests.api.test_entrega_repartidor import link as link
from tests.api.test_tablero import AHORA, entrar
from tests.api.test_tablero import cliente as cliente
from tests.api.test_tablero import ruta_para_salir as ruta_para_salir

pytestmark = pytest.mark.integracion

Ruta = tuple[int, dict[int, int]]


def _voy(cliente: TestClient, link: str, parada_id: int, **extra: Any) -> Any:
    cuerpo = {
        "estado": "LLEGANDO",
        "id_accion": str(uuid4()),
        "ocurrido_en": "2026-11-19T09:40:00-03:00",
        **extra,
    }
    return cliente.post(f"/api/repartidor/{link}/paradas/{parada_id}/estado", json=cuerpo)


def _estados(engine: Engine, paradas: dict[int, int]) -> dict[int, EstadoParada]:
    with Session(engine) as s:
        return {orden: s.get_one(Parada, pid).estado for orden, pid in paradas.items()}


def test_voy_a_esta_mueve_el_llegando_y_lo_ve_el_panel(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    r = _voy(cliente, link, paradas[4])

    assert r.status_code == 200
    datos = r.json()
    assert datos["repetida"] is False
    assert datos["llegando_id"] == paradas[4]
    vista = _por_orden(datos)
    assert (vista[2]["estado"], vista[4]["estado"]) == ("EN_CAMINO", "LLEGANDO")
    assert vista[4]["puede_entregar"] is True
    with Session(engine) as s:
        ultimos = s.scalars(select(Evento).order_by(Evento.id.desc()).limit(2)).all()[::-1]
        assert [(e.parada_id, e.estado_nuevo, e.origen) for e in ultimos] == [
            (paradas[2], EstadoParada.EN_CAMINO, OrigenEvento.AUTOMATICO),
            (paradas[4], EstadoParada.LLEGANDO, OrigenEvento.REPARTIDOR),
        ]
        assert ultimos[1].ocurrido_en is not None  # hora del celular (RN-20)

    entrar(cliente)
    ruta = cliente.get("/api/panel/tablero").json()["rutas"][0]
    assert [(p["orden"], p["estado"]) for p in ruta["paradas"]] == [
        (2, "EN_CAMINO"),
        (4, "LLEGANDO"),
    ]


def test_el_cliente_elegido_ve_que_esta_llegando(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    with Session(engine) as s:
        token = link_de_seguimiento(s, paradas[4], AHORA).link.token
        s.commit()

    assert _voy(cliente, link, paradas[4]).status_code == 200

    with Session(engine) as s:
        vista = seguimiento_por_token(s, token, AHORA)
        assert vista is not None
        assert vista.estado_texto == "Tu pedido está llegando, sos la próxima entrega"


def test_el_mismo_toque_reenviado_no_duplica(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    clave = str(uuid4())
    assert _voy(cliente, link, paradas[4], id_accion=clave).status_code == 200
    antes = _eventos(engine)
    segunda = _voy(cliente, link, paradas[4], id_accion=clave)
    assert segunda.status_code == 200
    assert segunda.json()["repetida"] is True
    assert _eventos(engine) == antes


def test_en_la_que_ya_es_llegando_no_cambia_nada(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    antes = _eventos(engine)
    r = _voy(cliente, link, paradas[2])
    assert r.status_code == 200
    assert r.json()["repetida"] is True
    assert _eventos(engine) == antes


def test_al_entregar_la_elegida_sigue_el_orden(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    _voy(cliente, link, paradas[4])
    r = cliente.post(
        f"/api/repartidor/{link}/paradas/{paradas[4]}/estado",
        json={"estado": "ENTREGADA", "cobrado": True, "id_accion": str(uuid4())},
    )
    assert r.status_code == 200
    # Queda abierta solo la 2: RN-12 la vuelve a poner LLEGANDO.
    assert _estados(engine, paradas) == {2: EstadoParada.LLEGANDO, 4: EstadoParada.ENTREGADA}


def test_antes_de_salir_hace_salir_la_ruta(
    cliente: TestClient, engine: Engine, ruta_para_salir: Ruta, link: str
) -> None:
    _, paradas = ruta_para_salir
    r = _voy(cliente, link, paradas[4])
    assert r.status_code == 200
    assert _estados(engine, paradas) == {2: EstadoParada.EN_CAMINO, 4: EstadoParada.LLEGANDO}


def test_una_parada_cerrada_no_se_elige(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str
) -> None:
    _, paradas = en_camino
    with Session(engine) as s:
        cambiar_estado(s, paradas[4], EstadoParada.ENTREGADA, OrigenEvento.PANEL, AHORA)
        s.commit()
    r = _voy(cliente, link, paradas[4])
    assert r.status_code == 409
    assert _estados(engine, paradas)[2] is EstadoParada.LLEGANDO


@pytest.mark.parametrize("extra", [{"cobrado": True}, {"nota": "algo"}, {"motivo": "RECHAZO"}])
def test_voy_a_esta_no_lleva_cobro_nota_ni_motivo(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, extra: dict[str, Any]
) -> None:
    _, paradas = en_camino
    antes = _eventos(engine)
    assert _voy(cliente, link, paradas[4], **extra).status_code == 422
    assert _eventos(engine) == antes
