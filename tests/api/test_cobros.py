"""HU-17 con login, link del repartidor y Postgres reales. Solo datos ficticios."""

import re
from collections.abc import Iterator
from datetime import UTC, datetime
from secrets import token_urlsafe
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import reloj
from seguimiento.api.limite import limitador_publico
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago, OrigenEvento
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_links import crear_link_repartidor
from seguimiento.infra.servicio_recorrido import alta_parada, salir_ruta

pytestmark = pytest.mark.integracion
AHORA = datetime(2026, 12, 1, 14, tzinfo=UTC)
COBROS = "/api/panel/cobros"

# orden -> forma de pago. El 5 es una transferencia: no entra en el resumen de efectivo.
FORMAS = {
    1: FormaPago.EFECTIVO,
    2: FormaPago.EFECTIVO,
    3: FormaPago.EFECTIVO,
    4: FormaPago.EFECTIVO,
    5: FormaPago.TRANSFERENCIA,
}


@pytest.fixture
def escenario(engine: Engine) -> Iterator[tuple[TestClient, dict[int, int], str]]:
    """Cinco paradas ficticias, la ruta ya salió. Devuelve el cliente logueado y orden -> id."""

    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    clave = token_urlsafe(20)
    with Session(engine) as s:
        crear_usuario(s, "operador_ficticio", clave)
        ruta = Ruta(fecha=AHORA.date(), repartidor="Repartidor Ficticio")
        s.add(ruta)
        s.flush()
        ids: dict[int, int] = {}
        for orden, forma in FORMAS.items():
            pedido = Pedido(
                comprobante=f"FB9999-0000{orden}000",
                nombre=f"Cliente Ficticio {orden}",
            )
            s.add(pedido)
            s.flush()
            # Como deja la importación: efectivo en Sin dato, el resto No aplica (RN-13).
            cobro = Cobro.SIN_DATO if forma is FormaPago.EFECTIVO else Cobro.NO_APLICA
            ids[orden] = alta_parada(
                s, ruta.id, pedido.id, orden, AHORA, forma_pago=forma, cobro=cobro
            ).id
        salir_ruta(s, ruta.id, OrigenEvento.PANEL, AHORA)
        token = crear_link_repartidor(s, ruta.id, AHORA).link.token
        s.commit()

    limitador_publico.reiniciar()
    app.dependency_overrides.update(
        {get_session: sesion, ahora: lambda: AHORA, reloj: lambda: AHORA}
    )
    try:
        with TestClient(app, base_url="https://testserver", follow_redirects=False) as cliente:
            formulario = cliente.get("/login")
            csrf = re.search(r'name="csrf" value="([^"]+)"', formulario.text)
            assert csrf is not None
            login = cliente.post(
                "/login", data={"usuario": "operador_ficticio", "clave": clave, "csrf": csrf[1]}
            )
            assert login.status_code == 303
            panel = cliente.get("/")
            csrf = re.search(r'name="csrf-token" content="([^"]+)"', panel.text)
            assert csrf is not None
            cliente.headers["X-CSRF-Token"] = csrf[1]
            yield cliente, ids, token
    finally:
        app.dependency_overrides.clear()
        limitador_publico.reiniciar()


def _entregar_como_repartidor(
    cliente: TestClient, token: str, parada_id: int, *, cobrado: bool
) -> None:
    r = cliente.post(
        f"/api/repartidor/{token}/paradas/{parada_id}/estado",
        json={"estado": "ENTREGADA", "id_accion": str(uuid4()), "cobrado": cobrado},
    )
    assert r.status_code == 200, r.text


def _entregar_desde_el_panel(cliente: TestClient, parada_id: int) -> None:
    r = cliente.post(
        f"/api/panel/paradas/{parada_id}/estado", json={"estado": "ENTREGADA", "origen": "PANEL"}
    )
    assert r.status_code == 200, r.text


def _tres_entregas(cliente: TestClient, ids: dict[int, int], token: str) -> None:
    """Parada 1 en Sí, 2 en No, 3 entregada por el panel (Sin dato). La 4 sigue abierta."""
    _entregar_como_repartidor(cliente, token, ids[1], cobrado=True)
    _entregar_como_repartidor(cliente, token, ids[2], cobrado=False)
    _entregar_desde_el_panel(cliente, ids[3])


def _resumen(cliente: TestClient) -> dict[str, Any]:
    r = cliente.get(COBROS)
    assert r.status_code == 200
    (ruta,) = r.json()["rutas"]
    return ruta


def _eventos(engine: Engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(Evento)) or 0


def test_tres_paradas_dan_1_si_1_no_1_sin_dato(
    escenario: tuple[TestClient, dict[int, int], str],
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)
    ruta = _resumen(cliente)

    assert ruta["repartidor"] == "Repartidor Ficticio"
    assert ruta["totales"] == {"si": 1, "no": 1, "sin_dato": 1, "sin_entregar": 1, "entregadas": 3}
    por_orden = {p["orden"]: p for p in ruta["paradas"]}
    assert sorted(por_orden) == [1, 2, 3, 4]  # la transferencia no está
    assert [por_orden[o]["cobro_texto"] for o in (1, 2, 3)] == ["Sí", "No", "Sin dato"]
    assert por_orden[1]["cliente"] == "Cliente Ficticio 1"
    assert por_orden[3]["estado_texto"] == "Entregada"
    assert (por_orden[3]["editable"], por_orden[4]["editable"]) == (True, False)


def test_un_dia_sin_efectivo_viene_vacio_y_la_fecha_se_puede_elegir(
    escenario: tuple[TestClient, dict[int, int], str],
) -> None:
    cliente, _, _ = escenario
    assert cliente.get(COBROS).json()["fecha"] == "2026-12-01"
    otro = cliente.get(COBROS, params={"fecha": "2026-11-30"}).json()
    assert otro == {"fecha": "2026-11-30", "rutas": []}
    assert cliente.get(COBROS, params={"fecha": "no es fecha"}).status_code == 422


def test_editar_el_cobro_cambia_los_totales_y_queda_en_el_historial(
    escenario: tuple[TestClient, dict[int, int], str], engine: Engine
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)
    estado_antes = _resumen(cliente)["paradas"][2]["estado"]

    r = cliente.post(f"{COBROS}/paradas/{ids[3]}", json={"cobro": "SI", "esperado": "SIN_DATO"})
    assert r.status_code == 204

    ruta = _resumen(cliente)
    assert ruta["totales"]["si"] == 2 and ruta["totales"]["sin_dato"] == 0
    assert ruta["paradas"][2]["estado"] == estado_antes  # solo cambió el cobro

    historial = cliente.get(f"/api/panel/paradas/{ids[3]}/historial").json()
    ultimo = historial[-1]
    assert ultimo["detalle"] == "Cobro editado: Sin dato → Sí"
    assert (ultimo["estado_anterior"], ultimo["estado_nuevo"]) == ("ENTREGADA", "ENTREGADA")
    assert ultimo["origen"] == "PANEL" and ultimo["usuario_id"] is not None

    with Session(engine) as s:
        evento = s.scalars(
            select(Evento).where(Evento.parada_id == ids[3]).order_by(Evento.id.desc())
        ).first()
        assert evento is not None
        assert evento.datos["cobro_anterior"] == "SIN_DATO"
        assert evento.datos["cobro_nuevo"] == "SI"
        assert s.get_one(Parada, ids[3]).cobro is Cobro.SI
        assert s.get_one(Parada, ids[3]).estado is EstadoParada.ENTREGADA


def test_la_edicion_se_ve_en_el_detalle_del_pedido_de_la_busqueda(
    escenario: tuple[TestClient, dict[int, int], str],
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)
    assert cliente.post(f"{COBROS}/paradas/{ids[3]}", json={"cobro": "NO"}).status_code == 204
    detalle = cliente.get(f"/api/panel/busqueda/paradas/{ids[3]}")
    assert detalle.status_code == 200
    assert "Cobro editado: Sin dato → No" in detalle.text


def test_repetir_la_misma_edicion_no_duplica_el_historial(
    escenario: tuple[TestClient, dict[int, int], str], engine: Engine
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)
    cuerpo = {"cobro": "NO"}
    assert cliente.post(f"{COBROS}/paradas/{ids[3]}", json=cuerpo).status_code == 204
    antes = _eventos(engine)
    assert cliente.post(f"{COBROS}/paradas/{ids[3]}", json=cuerpo).status_code == 204
    assert _eventos(engine) == antes


def test_cada_cambio_real_deja_su_propio_evento_y_el_que_no_cambia_nada_no(
    escenario: tuple[TestClient, dict[int, int], str],
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)  # la parada 1 ya está en Sí
    for cobro in ("SI", "NO", "SIN_DATO"):
        assert cliente.post(f"{COBROS}/paradas/{ids[1]}", json={"cobro": cobro}).status_code == 204
    historial = cliente.get(f"/api/panel/paradas/{ids[1]}/historial").json()
    assert [e["detalle"] for e in historial if e["detalle"]] == [
        "Cobro editado: Sí → No",
        "Cobro editado: No → Sin dato",
    ]


def test_si_el_cobro_ya_cambio_no_se_pisa(
    escenario: tuple[TestClient, dict[int, int], str], engine: Engine
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)
    antes = _eventos(engine)
    r = cliente.post(f"{COBROS}/paradas/{ids[1]}", json={"cobro": "NO", "esperado": "SIN_DATO"})
    assert r.status_code == 409
    assert _eventos(engine) == antes
    assert _resumen(cliente)["paradas"][0]["cobro"] == "SI"


@pytest.mark.parametrize(("orden", "motivo"), [(4, "entregada"), (5, "efectivo")])
def test_no_se_edita_lo_que_no_es_una_entrega_en_efectivo(
    escenario: tuple[TestClient, dict[int, int], str], engine: Engine, orden: int, motivo: str
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)
    if orden == 5:
        _entregar_desde_el_panel(cliente, ids[5])
    antes = _eventos(engine)
    r = cliente.post(f"{COBROS}/paradas/{ids[orden]}", json={"cobro": "SI"})
    assert r.status_code == 409
    assert motivo in r.json()["detail"]
    assert _eventos(engine) == antes


def test_entrada_invalida_y_parada_inexistente(
    escenario: tuple[TestClient, dict[int, int], str],
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)
    for cuerpo in ({"cobro": "NO_APLICA"}, {"cobro": "tal vez"}, {}):
        assert cliente.post(f"{COBROS}/paradas/{ids[1]}", json=cuerpo).status_code == 422
    assert cliente.post(f"{COBROS}/paradas/999999", json={"cobro": "SI"}).status_code == 404


def test_editar_exige_sesion_y_csrf_y_la_pantalla_pide_login(
    escenario: tuple[TestClient, dict[int, int], str],
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)
    pantalla = cliente.get("/cobros")
    assert pantalla.status_code == 200
    assert 'id="contador-alertas"' in pantalla.text
    assert "/cobros" in cliente.get("/").text and "/cobros" in cliente.get("/tablero").text

    csrf = cliente.headers.pop("X-CSRF-Token")
    assert cliente.post(f"{COBROS}/paradas/{ids[1]}", json={"cobro": "NO"}).status_code == 403
    cliente.headers["X-CSRF-Token"] = csrf
    cliente.cookies.clear()
    assert cliente.get(COBROS).status_code == 401
    assert cliente.post(f"{COBROS}/paradas/{ids[1]}", json={"cobro": "NO"}).status_code == 401
    assert cliente.get("/cobros").headers["location"] == "/login"


def test_la_edicion_no_toca_el_estado_ni_la_regla_de_la_siguiente_parada(
    escenario: tuple[TestClient, dict[int, int], str], engine: Engine
) -> None:
    cliente, ids, token = escenario
    _tres_entregas(cliente, ids, token)
    with Session(engine) as s:
        antes = [(p.id, p.estado, p.cobro) for p in s.scalars(select(Parada).order_by(Parada.id))]
    assert cliente.post(f"{COBROS}/paradas/{ids[3]}", json={"cobro": "NO"}).status_code == 204
    with Session(engine) as s:
        despues = [(p.id, p.estado, p.cobro) for p in s.scalars(select(Parada).order_by(Parada.id))]
    cambiadas = [(a, b) for a, b in zip(antes, despues, strict=True) if a != b]
    assert [(a[0], a[2], b[2]) for a, b in cambiadas] == [(ids[3], Cobro.SIN_DATO, Cobro.NO)]
    assert all(a[1] == b[1] for a, b in cambiadas)
