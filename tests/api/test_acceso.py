"""HU-01: login, logout, cookies, CSRF y protección del panel, contra Postgres real."""

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from seguimiento.api.acceso import reloj
from seguimiento.api.main import app
from seguimiento.infra.db import get_session
from seguimiento.infra.servicio_acceso import crear_usuario

pytestmark = pytest.mark.integracion

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
CLAVE = "clave-ficticia-1"  # dato de prueba


@pytest.fixture
def hora() -> dict[str, datetime]:
    return {"ahora": T0}


@pytest.fixture
def cliente(engine: Engine, hora: dict[str, datetime]) -> Iterator[TestClient]:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    with Session(engine) as s:
        crear_usuario(s, "maria", CLAVE)
        s.commit()
    app.dependency_overrides[get_session] = sesion
    app.dependency_overrides[reloj] = lambda: hora["ahora"]
    # https://: las cookies Secure solo viajan por https
    yield TestClient(app, base_url="https://testserver", follow_redirects=False)
    app.dependency_overrides.clear()


def _csrf_del_formulario(cliente: TestClient) -> str:
    pagina = cliente.get("/login")
    return re.search(r'name="csrf" value="([^"]+)"', pagina.text).group(1)  # type: ignore[union-attr]


def _entrar(cliente: TestClient, usuario: str = "maria", clave: str = CLAVE):
    return cliente.post(
        "/login", data={"usuario": usuario, "clave": clave, "csrf": _csrf_del_formulario(cliente)}
    )


def test_sin_sesion_la_portada_redirige_al_login(cliente: TestClient) -> None:
    r = cliente.get("/")
    assert (r.status_code, r.headers["location"]) == (303, "/login")


def test_sin_sesion_la_api_del_panel_responde_401(cliente: TestClient) -> None:
    assert cliente.get("/api/panel/paradas/1/historial").status_code == 401
    assert cliente.post("/api/panel/paradas/1/estado", json={}).status_code == 401
    assert cliente.post("/api/rutas/1/link-repartidor", json={}).status_code == 401


def test_health_sigue_abierto(cliente: TestClient) -> None:
    assert cliente.get("/health").status_code == 200


def test_login_correcto_entra_y_la_cookie_es_segura(cliente: TestClient) -> None:
    r = _entrar(cliente)
    assert (r.status_code, r.headers["location"]) == (303, "/")
    cookie = r.headers["set-cookie"].lower()
    for parte in ("httponly", "secure", "samesite=lax", "max-age=43200"):
        assert parte in cookie
    portada = cliente.get("/")
    assert portada.status_code == 200
    assert "maria" in portada.text
    assert "Cerrar sesión" in portada.text


def test_login_incorrecto_no_dice_cual_fallo(cliente: TestClient) -> None:
    mala_clave = _entrar(cliente, clave="otra-clave-larga")
    no_existe = _entrar(cliente, usuario="fantasma")
    for r in (mala_clave, no_existe):
        assert r.status_code == 401
        assert "Usuario o contraseña incorrectos" in r.text
        assert "set-cookie" not in r.headers or "sesion=" not in r.headers["set-cookie"]


def _aviso_de_error(r) -> str:  # type: ignore[no-untyped-def]
    return re.search(r'<p class="error"[^>]*>(.*?)</p>', r.text).group(1)  # type: ignore[union-attr]


def test_sexto_intento_bloqueado_aunque_la_clave_sea_correcta(cliente: TestClient) -> None:
    for _ in range(5):
        assert _entrar(cliente, clave="otra-clave-larga").status_code == 401
    r = _entrar(cliente)
    assert r.status_code == 401
    assert "sesion=" not in r.headers.get("set-cookie", "")
    assert "15 minutos" in r.text


def test_el_bloqueo_no_delata_si_el_usuario_existe(cliente: TestClient) -> None:
    """TT-08: un usuario bloqueado responde igual que uno inexistente."""
    for _ in range(5):
        _entrar(cliente, clave="otra-clave-larga")
    bloqueado = _entrar(cliente)
    no_existe = _entrar(cliente, usuario="fantasma")
    assert bloqueado.status_code == no_existe.status_code == 401
    assert _aviso_de_error(bloqueado) == _aviso_de_error(no_existe)


def test_el_login_tiene_tope_por_ip(cliente: TestClient) -> None:
    for _ in range(10):
        assert _entrar(cliente, usuario="fantasma").status_code == 401
    r = _entrar(cliente)
    assert r.status_code == 429
    assert r.headers["retry-after"] == "60"


def test_las_sesiones_vencidas_no_se_acumulan(
    cliente: TestClient, engine: Engine, hora: dict[str, datetime]
) -> None:
    from sqlalchemy import func, select

    from seguimiento.infra.modelos import SesionPanel

    assert _entrar(cliente).status_code == 303
    hora["ahora"] = T0 + timedelta(hours=13)  # la primera ya venció y nadie la volvió a usar
    assert _entrar(cliente).status_code == 303
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(SesionPanel)) == 1


def test_pasados_15_minutos_vuelve_a_entrar(cliente: TestClient, hora: dict[str, datetime]) -> None:
    for _ in range(5):
        _entrar(cliente, clave="otra-clave-larga")
    hora["ahora"] = T0 + timedelta(minutes=15)
    assert _entrar(cliente).status_code == 303


def test_el_login_exige_el_token_csrf(cliente: TestClient) -> None:
    cliente.get("/login")
    r = cliente.post("/login", data={"usuario": "maria", "clave": CLAVE, "csrf": "falso"})
    assert r.status_code == 403


def test_la_sesion_vence_a_las_12_horas(cliente: TestClient, hora: dict[str, datetime]) -> None:
    _entrar(cliente)
    hora["ahora"] = T0 + timedelta(hours=11, minutes=59)
    assert cliente.get("/").status_code == 200
    hora["ahora"] = T0 + timedelta(hours=12)
    r = cliente.get("/")
    assert (r.status_code, r.headers["location"]) == (303, "/login")
    assert cliente.get("/api/panel/paradas/1/historial").status_code == 401


def _token_csrf_de_sesion(cliente: TestClient) -> str:
    portada = cliente.get("/")
    return re.search(r'name="csrf-token" content="([^"]+)"', portada.text).group(1)  # type: ignore[union-attr]


def test_cerrar_sesion_exige_csrf_y_termina_la_sesion(cliente: TestClient) -> None:
    _entrar(cliente)
    assert cliente.post("/logout", data={"csrf": "falso"}).status_code == 403
    assert cliente.get("/").status_code == 200  # sigue adentro
    r = cliente.post("/logout", data={"csrf": _token_csrf_de_sesion(cliente)})
    assert (r.status_code, r.headers["location"]) == (303, "/login")
    assert cliente.get("/").status_code == 303


def test_la_api_exige_csrf_en_los_metodos_que_cambian_datos(cliente: TestClient) -> None:
    _entrar(cliente)
    r = cliente.post("/api/panel/paradas/1/estado", json={})
    assert r.status_code == 403  # sin cabecera X-CSRF-Token
    r = cliente.post(
        "/api/panel/paradas/1/estado",
        json={},
        headers={"X-CSRF-Token": _token_csrf_de_sesion(cliente)},
    )
    assert r.status_code == 422  # pasó la sesión y el CSRF; falla recién la validación del cuerpo
    assert cliente.get("/api/panel/paradas/1/historial").status_code == 404  # GET sin CSRF
