from fastapi.testclient import TestClient

from seguimiento.api.main import app, verificar_base


def _cliente(base_ok: bool) -> TestClient:
    app.dependency_overrides[verificar_base] = lambda: base_ok
    return TestClient(app)


def test_health_ok() -> None:
    respuesta = _cliente(True).get("/health")
    assert respuesta.status_code == 200
    assert respuesta.json() == {"status": "ok", "database": "ok"}


def test_health_sin_base() -> None:
    respuesta = _cliente(False).get("/health")
    assert respuesta.status_code == 503
    assert respuesta.json()["status"] == "error"


def teardown_function() -> None:
    app.dependency_overrides.clear()
