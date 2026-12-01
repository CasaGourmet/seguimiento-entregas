"""Fixtures de integración: Postgres real, solo si hay TEST_DATABASE_URL.

Local:  docker compose up -d db, y
        TEST_DATABASE_URL=postgresql+psycopg://usuario:clave@localhost:5432/postgres pytest
En CI corre en el job "migraciones". Sin la variable, estas pruebas se omiten.
"""

import os
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("TEST_DATABASE_URL"):
        return
    omitir = pytest.mark.skip(reason="falta TEST_DATABASE_URL (Postgres de pruebas)")
    for item in items:
        if "integracion" in item.keywords:
            item.add_marker(omitir)


@pytest.fixture
def url_base_vacia() -> Iterator[str]:
    """Crea una base nueva y vacía para la prueba y la borra al terminar."""
    admin_url = make_url(os.environ["TEST_DATABASE_URL"])
    nombre = f"tt05_{uuid.uuid4().hex[:12]}"
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{nombre}"'))
    try:
        yield admin_url.set(database=nombre).render_as_string(hide_password=False)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def engine(url_base_vacia: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """Base vacía con las migraciones aplicadas hasta `head`."""
    from alembic import command

    from seguimiento.infra import config, db
    from tests.infra.alembic_util import configuracion_alembic

    monkeypatch.setenv("DATABASE_URL", url_base_vacia)
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    command.upgrade(configuracion_alembic(), "head")
    motor = create_engine(url_base_vacia)
    try:
        yield motor
    finally:
        motor.dispose()
        config.get_settings.cache_clear()
        db.get_engine.cache_clear()


@pytest.fixture(autouse=True)
def _reiniciar_topes_de_peticiones() -> Iterator[None]:
    """Los topes por IP viven en memoria: que una prueba no le gaste el cupo a la siguiente."""
    from seguimiento.api.limite import limitador_login, limitador_publico

    limitador_login.reiniciar()
    limitador_publico.reiniciar()
    yield
