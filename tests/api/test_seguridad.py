"""TT-08 (RNF-15, RNF-19, RNF-20): HTTPS, cabeceras de seguridad y documentación cerrada.

No necesita base de datos: las rutas que se usan acá no la tocan.
"""

import subprocess
import sys
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from seguimiento.api.main import app
from seguimiento.infra import config

BASE = "https://seguimiento.ejemplo.test"


@pytest.fixture
def entorno(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://x:x@localhost/x")
    monkeypatch.setenv("BASE_PUBLICA", BASE)
    monkeypatch.setenv("PROXIES_DE_CONFIANZA", "1")
    config.get_settings.cache_clear()
    yield monkeypatch
    config.get_settings.cache_clear()


@pytest.fixture
def cliente(entorno: pytest.MonkeyPatch) -> TestClient:
    # Como llega desde Railway: el proxy avisa que el pedido original fue por https.
    return TestClient(app, follow_redirects=False, headers={"X-Forwarded-Proto": "https"})


@pytest.mark.parametrize("ruta", ["/login", "/robots.txt", "/s/AbCdEfGhIjKlMnOpQrStUv"])
def test_toda_respuesta_lleva_las_cabeceras_de_seguridad(cliente: TestClient, ruta: str) -> None:
    r = cliente.get(ruta)
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "noindex" in r.headers["x-robots-tag"]
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_tambien_las_respuestas_de_error_de_la_api(cliente: TestClient) -> None:
    r = cliente.get("/api/panel/tablero")
    assert r.status_code == 401
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "noindex" in r.headers["x-robots-tag"]


def test_lo_que_fija_una_ruta_se_respeta(cliente: TestClient) -> None:
    r = cliente.get("/login")
    assert r.headers["cache-control"] == "no-store"


def test_http_detras_del_proxy_redirige_a_https_con_la_direccion_publica(
    cliente: TestClient,
) -> None:
    r = cliente.get("/login?x=1", headers={"X-Forwarded-Proto": "http", "Host": "evil.example"})
    assert r.status_code == 308  # conserva el método
    assert r.headers["location"] == f"{BASE}/login?x=1"  # no se usa el Host que mandó el cliente


def test_health_no_se_redirige_porque_lo_consulta_el_hosting(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from seguimiento.api.main import verificar_base

    app.dependency_overrides[verificar_base] = lambda: True
    try:
        r = cliente.get("/health", headers={"X-Forwarded-Proto": "http"})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200


def test_si_el_proxy_no_avisa_el_protocolo_no_se_redirige(entorno: pytest.MonkeyPatch) -> None:
    sin_aviso = TestClient(app, follow_redirects=False)
    assert sin_aviso.get("/login").status_code == 200  # evita un bucle de redirecciones


def test_con_https_manda_hsts_y_no_redirige(cliente: TestClient) -> None:
    r = cliente.get("/login", headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 200
    assert r.headers["strict-transport-security"] == "max-age=31536000"


def test_sin_proxy_de_confianza_no_se_redirige_ni_se_le_cree_al_cliente(
    entorno: pytest.MonkeyPatch,
) -> None:
    """Sin PROXIES_DE_CONFIANZA la app no ve el https: redirigir armaría un bucle."""
    entorno.setenv("PROXIES_DE_CONFIANZA", "0")
    config.get_settings.cache_clear()
    directo = TestClient(app, follow_redirects=False)
    r = directo.get("/login", headers={"X-Forwarded-Proto": "http"})
    assert r.status_code == 200
    assert "strict-transport-security" not in r.headers


def test_sin_https_en_la_direccion_publica_no_hay_a_donde_redirigir(
    cliente: TestClient, entorno: pytest.MonkeyPatch
) -> None:
    entorno.setenv("BASE_PUBLICA", "http://localhost:8000")
    config.get_settings.cache_clear()
    assert cliente.get("/login", headers={"X-Forwarded-Proto": "http"}).status_code == 200


def test_forzar_https_se_puede_apagar(cliente: TestClient, entorno: pytest.MonkeyPatch) -> None:
    entorno.setenv("FORZAR_HTTPS", "false")
    config.get_settings.cache_clear()
    assert cliente.get("/login", headers={"X-Forwarded-Proto": "http"}).status_code == 200


@pytest.mark.parametrize("ruta", ["/docs", "/redoc", "/openapi.json"])
def test_la_documentacion_de_la_api_esta_cerrada(cliente: TestClient, ruta: str) -> None:
    assert cliente.get(ruta).status_code == 404


def _docs_url(docs_abiertas: str | None) -> str:
    entorno = {"DATABASE_URL": "postgresql+psycopg://x:x@localhost/x", "PATH": ""}
    if docs_abiertas is not None:
        entorno["DOCS_ABIERTAS"] = docs_abiertas
    salida = subprocess.run(
        [sys.executable, "-I", "-c", "from seguimiento.api.main import app; print(app.docs_url)"],
        env=entorno,
        capture_output=True,
        text=True,
        check=True,
    )
    return salida.stdout.strip()


def test_la_documentacion_solo_se_abre_con_docs_abiertas() -> None:
    assert _docs_url(None) == "None"
    assert _docs_url("true") == "/docs"


@pytest.fixture
def ruta_que_falla() -> Iterator[None]:
    """Una ruta de prueba que revienta con un mensaje que trae datos de un cliente ficticio."""

    async def explotar() -> None:
        raise ValueError("duplicate key (nombre)=(Cliente Ficticio Secreto)")

    app.add_api_route("/__explota", explotar)
    yield
    app.router.routes.pop()


def test_un_error_no_atrapado_sale_con_cabeceras_y_hsts(
    entorno: pytest.MonkeyPatch, ruta_que_falla: None
) -> None:
    """H-01: los 500 los arma ServerErrorMiddleware, por fuera del middleware de cabeceras."""
    cliente = TestClient(
        app,
        raise_server_exceptions=False,
        headers={"X-Forwarded-Proto": "https"},
    )
    r = cliente.get("/__explota")
    assert r.status_code == 500
    assert r.text == "Internal Server Error"  # cuerpo genérico
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "noindex" in r.headers["x-robots-tag"]
    assert r.headers["strict-transport-security"] == "max-age=31536000"


@pytest.mark.parametrize(
    ("cabecera", "esperado"),
    [("https, http", 308), ("http, https", 200), ("HTTP", 308), ("ftp", 200), ("", 200)],
)
def test_x_forwarded_proto_con_varios_valores_manda_el_ultimo(
    entorno: pytest.MonkeyPatch, cabecera: str, esperado: int
) -> None:
    cliente = TestClient(app, follow_redirects=False)
    r = cliente.get("/login", headers={"X-Forwarded-Proto": cabecera})
    assert r.status_code == esperado


def test_sin_configuracion_completa_el_middleware_no_rompe_el_pedido(
    entorno: pytest.MonkeyPatch,
) -> None:
    """H-05: /robots.txt no necesita base de datos ni configuración."""
    entorno.delenv("DATABASE_URL")
    config.get_settings.cache_clear()
    r = TestClient(app).get("/robots.txt")
    assert r.status_code == 200
    assert r.headers["x-frame-options"] == "DENY"


def test_el_filtro_de_logs_esta_instalado_en_uvicorn() -> None:
    """H-04: si alguien saca proteger_logs() de main, los errores vuelven a mostrar datos."""
    import logging

    from seguimiento.api.logs import FiltroTokens

    for nombre in ("uvicorn.access", "uvicorn.error"):
        assert any(isinstance(f, FiltroTokens) for f in logging.getLogger(nombre).filters)


_SERVIDOR = """
import sys
import uvicorn
from seguimiento.api.main import app

async def explotar():
    raise ValueError("duplicate key (nombre)=(Cliente Ficticio Secreto) telefono 1155550001")

app.add_api_route("/__explota", explotar)
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="info")
"""


def _puerto_libre() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_error_real_de_punta_a_punta_con_uvicorn(tmp_path: pytest.TempPathFactory) -> None:
    """H-04: servidor de verdad. El cliente ve un 500 con cabeceras y el log no trae datos."""
    import os
    import time
    import urllib.error
    import urllib.request

    puerto = _puerto_libre()
    entorno = {
        "DATABASE_URL": "postgresql+psycopg://x:x@localhost/x",
        "BASE_PUBLICA": BASE,
        "PROXIES_DE_CONFIANZA": "1",
        "PATH": os.environ.get("PATH", ""),
    }
    servidor = subprocess.Popen(
        [sys.executable, "-I", "-c", _SERVIDOR, str(puerto)],
        env=entorno,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        url = f"http://127.0.0.1:{puerto}"
        for _ in range(100):
            try:
                urllib.request.urlopen(f"{url}/robots.txt", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        pedido = urllib.request.Request(f"{url}/__explota", headers={"X-Forwarded-Proto": "https"})
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(pedido, timeout=5)
        assert error.value.code == 500
        assert error.value.headers["Strict-Transport-Security"] == "max-age=31536000"
        assert error.value.headers["X-Frame-Options"] == "DENY"
    finally:
        servidor.terminate()
        registro, _ = servidor.communicate(timeout=10)
    assert "ValueError" in registro  # el error sigue registrándose...
    assert "Cliente Ficticio Secreto" not in registro  # ...pero sin los datos
    assert "1155550001" not in registro
