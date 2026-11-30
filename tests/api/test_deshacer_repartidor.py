"""HU-11: el repartidor deshace su última acción desde el link (SRS CU-15, RN-12 c, RN-20).

Contra Postgres real. Reusa la ruta ficticia y el link de HU-09: orden 2 LLEGANDO
(transferencia) y orden 4 en efectivo. El reloj del servidor se mueve con `reloj`.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import Cobro, EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.infra.modelos import Evento, Parada
from seguimiento.infra.servicio_recorrido import cambiar_estado, cerrar_ruta_en_tanda
from tests.api.test_entrega_repartidor import AHORA, Ruta
from tests.api.test_entrega_repartidor import en_camino as en_camino
from tests.api.test_entrega_repartidor import link as link
from tests.api.test_tablero import cliente as cliente
from tests.api.test_tablero import entrar
from tests.api.test_tablero import ruta_para_salir as ruta_para_salir

pytestmark = pytest.mark.integracion


class Reloj:
    """Hora del servidor (RN-20) que la prueba puede adelantar."""

    def __init__(self) -> None:
        self.ahora = AHORA

    def avanzar(self, segundos: int) -> datetime:
        self.ahora += timedelta(seconds=segundos)
        return self.ahora


@pytest.fixture
def reloj(link: str) -> Iterator[Reloj]:
    r = Reloj()
    app.dependency_overrides[ahora] = lambda: r.ahora
    yield r


def _marcar(cliente: TestClient, link: str, parada_id: int, hora: datetime, **extra: Any) -> str:
    clave = str(uuid4())
    cuerpo = {
        "estado": "ENTREGADA",
        "id_accion": clave,
        "ocurrido_en": hora.isoformat(),
        **extra,
    }
    r = cliente.post(f"/api/repartidor/{link}/paradas/{parada_id}/estado", json=cuerpo)
    assert r.status_code == 200, r.text
    return clave


def _deshacer(
    cliente: TestClient, link: str, parada_id: int, deshace: str, hora: datetime, **extra: Any
) -> Any:
    cuerpo = {
        "id_accion": str(uuid4()),
        "deshace": deshace,
        "ocurrido_en": hora.isoformat(),
        **extra,
    }
    return cliente.post(f"/api/repartidor/{link}/paradas/{parada_id}/deshacer", json=cuerpo)


def _por_orden(datos: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {p["orden"]: p for p in datos["paradas"]}


def _eventos(engine: Engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(Evento)) or 0


def test_deshacer_una_entrega_vuelve_a_en_camino_y_recalcula_llegando(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    _, paradas = en_camino
    clave = _marcar(cliente, link, paradas[2], reloj.ahora)
    reloj.avanzar(30)

    r = _deshacer(cliente, link, paradas[2], clave, reloj.ahora)

    assert r.status_code == 200, r.text
    datos = r.json()
    assert datos["repetida"] is False
    vista = _por_orden(datos)
    # RN-12 (c): no queda ninguna cerrada, la primera abierta vuelve a ser LLEGANDO.
    assert (vista[2]["estado"], vista[2]["puede_entregar"]) == ("LLEGANDO", True)
    assert vista[4]["estado"] == "EN_CAMINO"
    assert datos["llegando_id"] == paradas[2]
    assert r.headers["Cache-Control"] == "no-store"
    with Session(engine) as s:
        ultimos = s.scalars(
            select(Evento).where(Evento.parada_id == paradas[2]).order_by(Evento.id.desc())
        ).all()
        deshacer = next(e for e in ultimos if e.origen is OrigenEvento.REPARTIDOR)
        assert (deshacer.estado_anterior, deshacer.estado_nuevo) == (
            EstadoParada.ENTREGADA,
            EstadoParada.EN_CAMINO,
        )
        assert deshacer.ocurrido_en is not None  # hora del celular (RN-20)
        # El evento de la entrega sigue ahí: los eventos no se borran (§10.3).
        assert any(e.estado_nuevo is EstadoParada.ENTREGADA for e in ultimos)


def test_deshacer_un_efectivo_vuelve_a_pedir_el_cobro(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    _, paradas = en_camino
    clave = _marcar(cliente, link, paradas[4], reloj.ahora, cobrado=True)
    reloj.avanzar(10)

    r = _deshacer(cliente, link, paradas[4], clave, reloj.ahora)

    assert r.status_code == 200, r.text
    vista = _por_orden(r.json())[4]
    assert (vista["cobro"], vista["cobrar_efectivo"]) == ("SIN_DATO", True)
    with Session(engine) as s:
        assert s.get_one(Parada, paradas[4]).cobro is Cobro.SIN_DATO


def test_deshacer_un_no_entregado_borra_motivo_y_nota_de_la_parada(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    _, paradas = en_camino
    clave = _marcar(
        cliente,
        link,
        paradas[2],
        reloj.ahora,
        estado="NO_ENTREGADA",
        motivo="OTRO",
        nota="Nota ficticia",
    )
    reloj.avanzar(10)
    assert _deshacer(cliente, link, paradas[2], clave, reloj.ahora).status_code == 200
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[2])
        assert (parada.estado, parada.nota_no_entrega) == (EstadoParada.LLEGANDO, None)


def test_el_mismo_deshacer_reenviado_se_registra_una_vez(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    _, paradas = en_camino
    clave = _marcar(cliente, link, paradas[2], reloj.ahora)
    reloj.avanzar(10)
    del_deshacer = str(uuid4())
    primera = _deshacer(cliente, link, paradas[2], clave, reloj.ahora, id_accion=del_deshacer)
    antes = _eventos(engine)
    segunda = _deshacer(cliente, link, paradas[2], clave, reloj.ahora, id_accion=del_deshacer)

    assert primera.status_code == segunda.status_code == 200
    assert segunda.json()["repetida"] is True
    assert _eventos(engine) == antes


@pytest.mark.parametrize(("segundos", "codigo"), [(119, 200), (150, 200), (151, 409)])
def test_el_servidor_controla_los_2_minutos_con_30_s_de_tolerancia(
    cliente: TestClient,
    engine: Engine,
    en_camino: Ruta,
    link: str,
    reloj: Reloj,
    segundos: int,
    codigo: int,
) -> None:
    _, paradas = en_camino
    clave = _marcar(cliente, link, paradas[2], reloj.ahora)
    reloj.avanzar(segundos)
    antes = _eventos(engine)

    r = _deshacer(cliente, link, paradas[2], clave, reloj.ahora)

    assert r.status_code == codigo, r.text
    if codigo == 409:
        assert "2 minutos" in r.json()["detail"]
        assert _eventos(engine) == antes


def test_un_celular_adelantado_no_estira_el_plazo(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    """La hora del celular solo vale si no es posterior a la llegada al servidor (RN-20)."""
    _, paradas = en_camino
    clave = _marcar(cliente, link, paradas[2], reloj.ahora)
    reloj.avanzar(200)
    adelantada = reloj.ahora + timedelta(minutes=5)
    assert _deshacer(cliente, link, paradas[2], clave, adelantada).status_code == 409


def test_solo_se_deshace_la_ultima_accion(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    _, paradas = en_camino
    primera = _marcar(cliente, link, paradas[2], reloj.ahora)
    reloj.avanzar(10)
    _marcar(cliente, link, paradas[4], reloj.ahora, cobrado=False)
    reloj.avanzar(10)

    r = _deshacer(cliente, link, paradas[2], primera, reloj.ahora)

    assert r.status_code == 409
    assert "última" in r.json()["detail"]


def test_si_la_oficina_corrigio_la_parada_no_se_pisa(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    _, paradas = en_camino
    clave = _marcar(cliente, link, paradas[4], reloj.ahora, cobrado=True)
    reloj.avanzar(10)
    with Session(engine) as s:
        cambiar_estado(
            s,
            paradas[4],
            EstadoParada.NO_ENTREGADA,
            OrigenEvento.PANEL,
            reloj.ahora,
            motivo=MotivoNoEntrega.RECHAZO,
        )
        s.commit()
    reloj.avanzar(10)
    antes = _eventos(engine)

    r = _deshacer(cliente, link, paradas[4], clave, reloj.ahora)

    assert r.status_code == 409
    assert "oficina" in r.json()["detail"]
    assert _eventos(engine) == antes + 1
    with Session(engine) as s:
        parada = s.get_one(Parada, paradas[4])
        assert (parada.estado, parada.cobro) == (EstadoParada.NO_ENTREGADA, Cobro.SI)
        conflicto = parada.eventos[-1]
        assert conflicto.estado_anterior is conflicto.estado_nuevo is EstadoParada.NO_ENTREGADA
        assert (conflicto.datos["tipo_alerta"], conflicto.datos["accion"]) == (
            "CONFLICTO",
            "DESHACER",
        )


def test_si_la_oficina_cerro_el_resto_en_tanda_no_se_reabre(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    ruta_id, paradas = en_camino
    clave = _marcar(cliente, link, paradas[2], reloj.ahora)
    with Session(engine) as s:
        cerrar_ruta_en_tanda(s, ruta_id, OrigenEvento.PANEL, reloj.avanzar(10))
        s.commit()
    assert _deshacer(cliente, link, paradas[2], clave, reloj.avanzar(10)).status_code == 409


def test_el_panel_ve_la_parada_otra_vez_en_camino(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    _, paradas = en_camino
    clave = _marcar(cliente, link, paradas[2], reloj.ahora)
    assert _deshacer(cliente, link, paradas[2], clave, reloj.avanzar(5)).status_code == 200
    entrar(cliente)
    tablero = cliente.get("/api/panel/tablero").json()["rutas"][0]
    en_panel = {p["orden"]: p["estado"] for p in tablero["paradas"]}
    assert en_panel == {2: "LLEGANDO", 4: "EN_CAMINO"}


@pytest.mark.parametrize("falta", ["id_accion", "deshace"])
def test_sin_claves_se_rechaza_sin_escribir(
    cliente: TestClient, engine: Engine, en_camino: Ruta, link: str, reloj: Reloj, falta: str
) -> None:
    _, paradas = en_camino
    clave = _marcar(cliente, link, paradas[2], reloj.ahora)
    antes = _eventos(engine)
    cuerpo = {"id_accion": str(uuid4()), "deshace": clave}
    del cuerpo[falta]
    r = cliente.post(f"/api/repartidor/{link}/paradas/{paradas[2]}/deshacer", json=cuerpo)
    assert r.status_code == 422
    assert _eventos(engine) == antes


def test_una_accion_desconocida_es_un_conflicto(
    cliente: TestClient, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    _, paradas = en_camino
    _marcar(cliente, link, paradas[2], reloj.ahora)
    assert _deshacer(cliente, link, paradas[2], str(uuid4()), reloj.ahora).status_code == 409


def test_link_invalido_o_parada_ajena_responden_igual(
    cliente: TestClient, en_camino: Ruta, link: str, reloj: Reloj
) -> None:
    _, paradas = en_camino
    clave = _marcar(cliente, link, paradas[2], reloj.ahora)
    malo = _deshacer(cliente, "no-existe", paradas[2], clave, reloj.ahora)
    ajena = _deshacer(cliente, link, 999_999, clave, reloj.ahora)
    assert malo.status_code == ajena.status_code == 404
    assert malo.json() == ajena.json()
