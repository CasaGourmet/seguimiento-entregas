"""HU-14: la página de seguimiento del cliente, contra Postgres real. Solo datos ficticios."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import exigir_sesion_api
from seguimiento.api.limite import limitador_publico
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento, TipoLink
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Evento, LinkAcceso, Parada, Pedido, Ruta, Usuario
from seguimiento.infra.servicio_links import crear_link_repartidor

pytestmark = pytest.mark.integracion

MEDIODIA = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)  # 12:00 ART del día de la ruta
BASE = "https://seguimiento.ejemplo.test"

# Datos personales ficticios que NUNCA pueden aparecer en lo que ve el cliente (RN-14).
NOMBRE = "Cliente Ficticio Secreto"
TELEFONO = "11 5555-0099"
DIRECCION = "Calle Inventada 1234 Piso 5 - Pilar"
NOTA = "Nota interna del repartidor"
REPARTIDOR = "Repartidor Ficticio"
OTRO_COMPROBANTE = "FA9999-00000077"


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

    monkeypatch.setenv("BASE_PUBLICA", BASE)
    from seguimiento.infra import config

    config.get_settings.cache_clear()
    limitador_publico.reiniciar()
    app.dependency_overrides[get_session] = sesion
    app.dependency_overrides[ahora] = lambda: reloj["ahora"]
    app.dependency_overrides[exigir_sesion_api] = lambda: Usuario(id=1, username="operadora")
    yield TestClient(app)
    app.dependency_overrides.clear()
    config.get_settings.cache_clear()


@pytest.fixture
def ids(engine: Engine) -> dict[str, int]:
    """Ruta ficticia del 24/11: la parada 1 es la del cliente; la 2, otro pedido de la ruta."""
    with Session(engine) as s:
        ruta = Ruta(fecha=date(2026, 11, 24), repartidor=REPARTIDOR)
        s.add(ruta)
        s.flush()
        pedido = Pedido(comprobante="FA9999-00000001", nombre=NOMBRE, telefono=TELEFONO)
        otro = Pedido(comprobante=OTRO_COMPROBANTE, nombre="Otro Cliente", telefono="11 5555-0077")
        s.add_all([pedido, otro])
        s.flush()
        parada = Parada(
            ruta_id=ruta.id, pedido_id=pedido.id, orden=1, hora_aprox=time(10, 50),
            direccion=DIRECCION, localidad="Pilar", comentario="Tocar timbre 5B",
            estado=EstadoParada.EN_CAMINO,
        )  # fmt: skip
        segunda = Parada(
            ruta_id=ruta.id, pedido_id=otro.id, orden=2, localidad="Olivos",
            estado=EstadoParada.EN_CAMINO,
        )  # fmt: skip
        s.add_all([parada, segunda])
        s.flush()
        s.add(
            Evento(
                parada_id=parada.id,
                estado_anterior=EstadoParada.PROGRAMADA,
                estado_nuevo=EstadoParada.EN_CAMINO,
                origen=OrigenEvento.PANEL,
                recibido_en=datetime(2026, 11, 24, 12, 5, tzinfo=UTC),
            )
        )
        s.commit()
        return {"ruta": ruta.id, "parada": parada.id, "segunda": segunda.id}


def _cambiar(engine: Engine, parada_id: int, estado: EstadoParada, cuando: datetime) -> None:
    """Agrega el evento y actualiza la copia del estado, como hace el motor de estados."""
    with Session(engine) as s:
        parada = s.get(Parada, parada_id)
        assert parada is not None
        s.add(
            Evento(
                parada_id=parada_id,
                estado_anterior=parada.estado,
                estado_nuevo=estado,
                origen=OrigenEvento.REPARTIDOR,
                recibido_en=cuando,
                motivo=MotivoNoEntrega.OTRO if estado is EstadoParada.NO_ENTREGADA else None,
            )
        )
        parada.estado = estado
        if estado is EstadoParada.NO_ENTREGADA:
            parada.nota_no_entrega = NOTA
        s.commit()


def _link(cliente: TestClient, parada_id: int) -> str:
    r = cliente.post(f"/api/panel/paradas/{parada_id}/link-seguimiento")
    assert r.status_code in (200, 201), r.text
    return r.json()["url"].rsplit("/", 1)[1]


def _ver(cliente: TestClient, token: str):
    return cliente.get(f"/api/seguimiento/{token}")


# --- Link desde el panel ---


def test_el_panel_crea_el_link_y_si_lo_vuelve_a_pedir_devuelve_el_mismo(
    cliente: TestClient, ids: dict[str, int]
) -> None:
    primero = cliente.post(f"/api/panel/paradas/{ids['parada']}/link-seguimiento")
    assert primero.status_code == 201
    assert primero.json()["creado"] is True
    assert primero.json()["url"].startswith(f"{BASE}/s/")
    segundo = cliente.post(f"/api/panel/paradas/{ids['parada']}/link-seguimiento")
    assert segundo.status_code == 200
    assert segundo.json() == {"url": primero.json()["url"], "creado": False}


def test_el_token_tiene_128_bits_y_es_de_tipo_seguimiento(
    cliente: TestClient, engine: Engine, ids: dict[str, int]
) -> None:
    token = _link(cliente, ids["parada"])
    assert len(token) >= 22
    with Session(engine) as s:
        link = s.scalars(select(LinkAcceso).where(LinkAcceso.token == token)).one()
        assert link.tipo is TipoLink.SEGUIMIENTO
        assert link.parada_id == ids["parada"]


def test_parada_inexistente_responde_404(cliente: TestClient, ids: dict[str, int]) -> None:
    assert cliente.post("/api/panel/paradas/999999/link-seguimiento").status_code == 404


def test_pedir_el_link_exige_sesion(engine: Engine, ids: dict[str, int]) -> None:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = sesion
    try:
        r = TestClient(app).post(f"/api/panel/paradas/{ids['parada']}/link-seguimiento")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 401


# --- Lo que ve el cliente ---


def test_el_cliente_ve_su_pedido_en_lenguaje_claro(
    cliente: TestClient, ids: dict[str, int]
) -> None:
    r = _ver(cliente, _link(cliente, ids["parada"]))
    assert r.status_code == 200
    assert r.json() == {
        "comprobante": "FA9999-00000001",
        "localidad": "Pilar",
        "fecha": "24/11/2026",
        "estado": "EN_CAMINO",
        "estado_texto": "Tu pedido salió",
        "franja": "entre las 10:30 y las 12:30",
        "actualizado": "09:05",
        "final": False,
    }
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-robots-tag"] == "noindex, nofollow"


def test_llegando_y_entregado(cliente: TestClient, engine: Engine, ids: dict[str, int]) -> None:
    token = _link(cliente, ids["parada"])
    _cambiar(
        engine, ids["parada"], EstadoParada.LLEGANDO, datetime(2026, 11, 24, 13, 40, tzinfo=UTC)
    )
    llegando = _ver(cliente, token).json()
    assert llegando["estado_texto"] == "Tu pedido está llegando, sos la próxima entrega"
    assert llegando["actualizado"] == "10:40"
    _cambiar(
        engine, ids["parada"], EstadoParada.ENTREGADA, datetime(2026, 11, 24, 14, 2, tzinfo=UTC)
    )
    entregado = _ver(cliente, token).json()
    assert entregado["estado_texto"] == "Entregado"
    assert entregado["franja"] is None
    assert entregado["final"] is True


def test_no_entregada_no_muestra_nada_privado(
    cliente: TestClient, engine: Engine, ids: dict[str, int]
) -> None:
    token = _link(cliente, ids["parada"])
    _cambiar(engine, ids["parada"], EstadoParada.NO_ENTREGADA, MEDIODIA)
    api = _ver(cliente, token)
    pagina = cliente.get(f"/s/{token}")
    assert api.json()["estado_texto"] == "Hubo un problema con la entrega. Te vamos a contactar."
    for respuesta in (api, pagina):
        texto = respuesta.text
        for privado in (
            NOMBRE, TELEFONO, "5555", "Calle Inventada", "Piso 5", NOTA, "OTRO", "Tocar timbre",
            REPARTIDOR, OTRO_COMPROBANTE, "Olivos",
        ):  # fmt: skip
            assert privado not in texto, privado


def test_el_link_de_una_parada_no_da_acceso_a_otra(
    cliente: TestClient, ids: dict[str, int]
) -> None:
    uno = _ver(cliente, _link(cliente, ids["parada"])).json()
    dos = _ver(cliente, _link(cliente, ids["segunda"])).json()
    assert uno["comprobante"] != dos["comprobante"]
    assert dos["localidad"] == "Olivos"
    assert dos["actualizado"] is None  # sin eventos: no se inventa una hora


# --- Vencimiento (RN-15) y link inválido (CU-18 FA-1) ---


def test_vence_3_dias_despues_de_entregado(
    cliente: TestClient, engine: Engine, ids: dict[str, int], reloj: dict[str, datetime]
) -> None:
    token = _link(cliente, ids["parada"])
    entrega = datetime(2026, 11, 24, 14, 2, tzinfo=UTC)
    _cambiar(engine, ids["parada"], EstadoParada.ENTREGADA, entrega)
    reloj["ahora"] = entrega + timedelta(days=3)
    assert _ver(cliente, token).status_code == 200
    reloj["ahora"] = entrega + timedelta(days=3, seconds=1)
    assert _ver(cliente, token).status_code == 404


def test_si_la_parada_se_reabre_el_link_vuelve_a_servir(
    cliente: TestClient, engine: Engine, ids: dict[str, int], reloj: dict[str, datetime]
) -> None:
    token = _link(cliente, ids["parada"])
    entrega = datetime(2026, 11, 24, 14, 2, tzinfo=UTC)
    _cambiar(engine, ids["parada"], EstadoParada.NO_ENTREGADA, entrega)
    reloj["ahora"] = entrega + timedelta(days=3, hours=1)
    assert _ver(cliente, token).status_code == 404
    # La oficina la corrige: vuelve a EN_CAMINO y rige el vencimiento de la parada abierta
    # (3 días después del día de la ruta, RN-22), que todavía no pasó.
    _cambiar(engine, ids["parada"], EstadoParada.EN_CAMINO, reloj["ahora"])
    assert _ver(cliente, token).json()["estado"] == "EN_CAMINO"


def test_vencido_pedir_el_link_crea_uno_nuevo(
    cliente: TestClient, engine: Engine, ids: dict[str, int], reloj: dict[str, datetime]
) -> None:
    viejo = _link(cliente, ids["parada"])
    entrega = datetime(2026, 11, 24, 14, 2, tzinfo=UTC)
    _cambiar(engine, ids["parada"], EstadoParada.ENTREGADA, entrega)
    reloj["ahora"] = entrega + timedelta(days=5)
    r = cliente.post(f"/api/panel/paradas/{ids['parada']}/link-seguimiento")
    assert r.status_code == 201
    assert r.json()["url"].rsplit("/", 1)[1] != viejo


def test_inexistente_vencido_revocado_y_de_repartidor_responden_exactamente_igual(
    cliente: TestClient, engine: Engine, ids: dict[str, int], reloj: dict[str, datetime]
) -> None:
    revocado = _link(cliente, ids["segunda"])
    vencido = _link(cliente, ids["parada"])
    with Session(engine) as s:
        link = s.scalars(select(LinkAcceso).where(LinkAcceso.token == revocado)).one()
        link.revocado_en = MEDIODIA - timedelta(minutes=1)
        repartidor = crear_link_repartidor(s, ids["ruta"], MEDIODIA).link.token
        s.commit()
    _cambiar(engine, ids["parada"], EstadoParada.ENTREGADA, MEDIODIA)
    reloj["ahora"] = MEDIODIA + timedelta(days=3, seconds=1)
    respuestas = [_ver(cliente, t) for t in ("z" * 22, vencido, revocado, repartidor)]
    for r in respuestas:
        assert r.status_code == 404
        assert r.json() == {"detail": "Link no disponible"}
        assert r.headers["x-robots-tag"] == "noindex, nofollow"


def test_la_61_peticion_en_un_minuto_responde_429(cliente: TestClient) -> None:
    for _ in range(60):
        assert _ver(cliente, "z" * 22).status_code == 404
    assert _ver(cliente, "z" * 22).status_code == 429


# --- Página e indexación (RNF-19) ---


def test_la_pagina_es_la_misma_para_cualquier_token_y_no_lo_lleva(cliente: TestClient) -> None:
    uno = cliente.get("/s/" + "a" * 22)
    dos = cliente.get("/s/" + "b" * 22)
    assert uno.status_code == 200
    assert uno.text == dos.text
    assert "a" * 22 not in uno.text
    assert '<meta name="robots" content="noindex, nofollow">' in uno.text
    assert uno.headers["x-robots-tag"] == "noindex, nofollow"
    assert uno.headers["referrer-policy"] == "no-referrer"
    assert "Casa Gourmet" in uno.text
    assert "Este link ya no está disponible." in uno.text
    assert "60000" in uno.text  # se actualiza sola cada 60 s


def test_la_pagina_lleva_el_whatsapp_de_consultas_y_sigue_igual_para_cualquier_token(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """UX-03: el número es uno para todo el sitio; no depende del pedido ni del token."""
    from seguimiento.infra import config

    sin = cliente.get("/s/" + "a" * 22).text
    assert 'data-whatsapp=""' in sin
    monkeypatch.setenv("WHATSAPP_CONSULTAS", "11 5555-0000")  # ficticio
    config.get_settings.cache_clear()
    uno = cliente.get("/s/" + "a" * 22)
    dos = cliente.get("/s/" + "b" * 22)
    assert uno.text == dos.text
    assert 'data-whatsapp="5491155550000"' in uno.text
    assert uno.headers["x-robots-tag"] == "noindex, nofollow"
    assert uno.headers["cache-control"] == "no-store"


def test_robots_txt_no_deja_indexar_nada(cliente: TestClient) -> None:
    r = cliente.get("/robots.txt")
    assert r.status_code == 200
    assert r.text == "User-agent: *\nDisallow: /\n"
