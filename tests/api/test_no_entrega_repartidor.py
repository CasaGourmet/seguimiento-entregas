"""HU-10: el repartidor registra una entrega fallida ("No entregado") desde su link.

Contra Postgres real. Reusa la ruta, el link y las ayudas de HU-09: la respuesta trae la ruta
como la ve el celular, con la siguiente parada ya en LLEGANDO (RN-12).
"""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import Cobro, EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.infra.modelos import Evento, Parada
from seguimiento.infra.servicio_recorrido import cerrar_ruta_en_tanda
from tests.api.test_entrega_repartidor import (
    AHORA,
    Ruta,
)
from tests.api.test_entrega_repartidor import (
    en_camino as en_camino,
)
from tests.api.test_entrega_repartidor import (
    link as link,
)
from tests.api.test_tablero import cliente as cliente
from tests.api.test_tablero import entrar
from tests.api.test_tablero import ruta_para_salir as ruta_para_salir

pytestmark = pytest.mark.integracion

MOTIVOS = ["NO_HABIA_NADIE", "DIRECCION_INCORRECTA", "RECHAZO"]


def _no_entregar(cliente: TestClient, link: str, parada_id: int, **extra: Any) -> Any:
    cuerpo = {"estado": "NO_ENTREGADA", "id_accion": str(uuid4()), **extra}
    return cliente.post(f"/api/repartidor/{link}/paradas/{parada_id}/estado", json=cuerpo)


def _por_orden(datos: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {p["orden"]: p for p in datos["paradas"]}


def _eventos(engine: Engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(Evento)) or 0


@pytest.mark.parametrize("motivo", MOTIVOS)
def test_no_entrega_con_motivo_y_la_siguiente_pasa_a_llegando(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
    motivo: str,
) -> None:
    _, paradas = en_camino
    r = _no_entregar(
        cliente, link, paradas[2], motivo=motivo, ocurrido_en="2026-11-19T09:29:00-03:00"
    )

    assert r.status_code == 200
    datos = r.json()
    assert datos["repetida"] is False
    vista = _por_orden(datos)
    assert (vista[2]["estado"], vista[2]["puede_entregar"]) == ("NO_ENTREGADA", False)
    assert vista[4]["estado"] == "LLEGANDO"  # RN-12: la no entregada también cuenta como cierre
    assert datos["llegando_id"] == paradas[4]
    with Session(engine) as s:
        evento = s.scalars(
            select(Evento).where(Evento.parada_id == paradas[2]).order_by(Evento.id.desc())
        ).first()
        assert evento is not None
        assert (evento.estado_nuevo, evento.origen, evento.motivo) == (
            EstadoParada.NO_ENTREGADA,
            OrigenEvento.REPARTIDOR,
            MotivoNoEntrega(motivo),
        )
        assert evento.ocurrido_en is not None  # hora del celular (RN-20)


def test_con_otro_la_nota_queda_guardada_y_el_panel_ve_la_no_entrega(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
) -> None:
    _, paradas = en_camino
    r = _no_entregar(cliente, link, paradas[2], motivo="OTRO", nota="  Portón cerrado con candado ")

    assert r.status_code == 200
    with Session(engine) as s:
        assert s.get_one(Parada, paradas[2]).nota_no_entrega == "Portón cerrado con candado"
    entrar(cliente)
    tablero = cliente.get("/api/panel/tablero").json()["rutas"][0]
    en_panel = next(p for p in tablero["paradas"] if p["orden"] == 2)
    assert en_panel["estado"] == "NO_ENTREGADA"


def test_una_nota_opcional_se_acepta_con_cualquier_motivo(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
) -> None:
    _, paradas = en_camino
    r = _no_entregar(cliente, link, paradas[2], motivo="NO_HABIA_NADIE", nota="Timbre roto")
    assert r.status_code == 200
    with Session(engine) as s:
        assert s.get_one(Parada, paradas[2]).nota_no_entrega == "Timbre roto"


@pytest.mark.parametrize("nota", [None, "", "   "])
def test_con_otro_la_nota_es_obligatoria(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
    nota: str | None,
) -> None:
    _, paradas = en_camino
    antes = _eventos(engine)
    extra = {} if nota is None else {"nota": nota}

    assert _no_entregar(cliente, link, paradas[2], motivo="OTRO", **extra).status_code == 422
    assert _eventos(engine) == antes
    with Session(engine) as s:
        assert s.get_one(Parada, paradas[2]).estado is EstadoParada.LLEGANDO


@pytest.mark.parametrize(
    "extra",
    [
        {},  # sin motivo
        {"motivo": "INVENTADO"},
        {"motivo": "NO_HABIA_NADIE", "cobrado": False},  # el cobro es de las entregas
    ],
)
def test_una_no_entrega_mal_armada_se_rechaza_sin_escribir(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
    extra: dict[str, Any],
) -> None:
    _, paradas = en_camino
    antes = _eventos(engine)
    assert _no_entregar(cliente, link, paradas[2], **extra).status_code == 422
    assert _eventos(engine) == antes


def test_el_motivo_no_va_en_una_entrega(
    cliente: TestClient,
    en_camino: Ruta,
    link: str,
) -> None:
    _, paradas = en_camino
    cuerpo = {"estado": "ENTREGADA", "motivo": "RECHAZO", "id_accion": str(uuid4())}
    r = cliente.post(f"/api/repartidor/{link}/paradas/{paradas[2]}/estado", json=cuerpo)
    assert r.status_code == 422


def test_una_no_entrega_en_efectivo_no_pide_el_cobro_ni_lo_toca(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
) -> None:
    _, paradas = en_camino  # la parada de orden 4 es de efectivo
    r = _no_entregar(cliente, link, paradas[4], motivo="RECHAZO")

    assert r.status_code == 200
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[4])
        assert (parada.estado, parada.cobro) == (EstadoParada.NO_ENTREGADA, Cobro.SIN_DATO)


def test_el_mismo_toque_reenviado_se_registra_una_sola_vez(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
) -> None:
    _, paradas = en_camino
    clave = str(uuid4())
    primera = _no_entregar(cliente, link, paradas[2], motivo="RECHAZO", id_accion=clave)
    antes = _eventos(engine)
    segunda = _no_entregar(cliente, link, paradas[2], motivo="RECHAZO", id_accion=clave)

    assert primera.status_code == segunda.status_code == 200
    assert segunda.json()["repetida"] is True
    assert _por_orden(segunda.json())[2]["estado"] == "NO_ENTREGADA"
    assert _eventos(engine) == antes


def test_una_parada_que_ya_cerro_la_oficina_no_se_pisa(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
) -> None:
    ruta_id, paradas = en_camino
    with Session(engine) as s:
        cerrar_ruta_en_tanda(s, ruta_id, OrigenEvento.PANEL, AHORA)
        s.commit()
    antes = _eventos(engine)

    r = _no_entregar(cliente, link, paradas[2], motivo="OTRO", nota="Nadie atendió")

    assert r.status_code == 409
    assert _eventos(engine) == antes + 1
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[2])
        assert parada.estado is EstadoParada.ENTREGADA  # la cerró la oficina: no se pisa
        assert parada.nota_no_entrega is None
        assert parada.eventos[-1].datos["accion"] == "NO_ENTREGADA"
        assert "Nadie atendió" not in str(parada.eventos[-1].datos)


def test_una_entregada_no_se_cambia_a_no_entregada_desde_el_celular(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
) -> None:
    _, paradas = en_camino
    cuerpo = {"estado": "ENTREGADA", "id_accion": str(uuid4())}
    url = f"/api/repartidor/{link}/paradas/{paradas[2]}/estado"
    assert cliente.post(url, json=cuerpo).status_code == 200
    antes = _eventos(engine)

    assert _no_entregar(cliente, link, paradas[2], motivo="RECHAZO").status_code == 409
    assert _eventos(engine) == antes + 1


def test_la_ultima_parada_no_entregada_deja_la_ruta_sin_llegando(
    cliente: TestClient,
    en_camino: Ruta,
    link: str,
) -> None:
    _, paradas = en_camino
    assert _no_entregar(cliente, link, paradas[2], motivo="RECHAZO").status_code == 200
    r = _no_entregar(cliente, link, paradas[4], motivo="NO_HABIA_NADIE")

    assert r.status_code == 200
    assert r.json()["llegando_id"] is None
    assert {p["estado"] for p in r.json()["paradas"]} == {"NO_ENTREGADA"}


def test_el_link_de_otra_ruta_o_invalido_no_registra_nada(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
) -> None:
    _, paradas = en_camino
    antes = _eventos(engine)
    assert (
        _no_entregar(cliente, "token-que-no-existe", paradas[2], motivo="RECHAZO").status_code
        == 404
    )
    assert _eventos(engine) == antes
