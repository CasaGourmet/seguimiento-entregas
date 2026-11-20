from collections.abc import Iterator
from typing import Any

import pytest

from seguimiento.infra import config, db


@pytest.fixture(autouse=True)
def _limpiar_caches() -> Iterator[None]:
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    yield
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()


def test_base_no_disponible_devuelve_false(monkeypatch: pytest.MonkeyPatch) -> None:
    # Puerto 1: la conexión se rechaza enseguida, sin base real.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:1/d")
    assert db.base_disponible() is False


def test_el_engine_tiene_timeout_de_conexion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:1/d")
    capturado: dict[str, Any] = {}

    def falso_create_engine(url: str, **kwargs: Any) -> object:
        capturado.update(kwargs)
        return object()

    monkeypatch.setattr(db, "create_engine", falso_create_engine)
    db.get_engine()
    assert capturado["connect_args"]["connect_timeout"] == 3
