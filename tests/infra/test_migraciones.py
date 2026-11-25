"""Las migraciones son reversibles y coinciden con los modelos (contra una base vacía)."""

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from seguimiento.infra import config, db
from tests.infra.alembic_util import configuracion_alembic

pytestmark = pytest.mark.integracion

TABLAS = {
    "usuario",
    "importacion",
    "ruta",
    "pedido",
    "parada",
    "evento",
    "link_acceso",
    "sesion_panel",
}


def _tablas(url: str) -> set[str]:
    motor = create_engine(url)
    try:
        return set(inspect(motor).get_table_names()) - {"alembic_version"}
    finally:
        motor.dispose()


def test_subir_bajar_y_volver_a_subir(url_base_vacia: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", url_base_vacia)
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    cfg = configuracion_alembic()

    assert _tablas(url_base_vacia) == set()
    command.upgrade(cfg, "head")
    assert _tablas(url_base_vacia) == TABLAS
    command.downgrade(cfg, "base")
    assert _tablas(url_base_vacia) == set()
    command.upgrade(cfg, "head")
    assert _tablas(url_base_vacia) == TABLAS

    config.get_settings.cache_clear()
    db.get_engine.cache_clear()


def test_las_migraciones_no_se_apartan_de_los_modelos(engine) -> None:
    with engine.connect() as conn:
        diferencias = compare_metadata(MigrationContext.configure(conn), db.Base.metadata)
    assert diferencias == []
