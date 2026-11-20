import pytest
from pydantic import ValidationError

from seguimiento.infra.config import Settings


def test_sin_database_url_no_arranca(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_lee_database_url_del_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/d")
    assert Settings(_env_file=None).database_url.endswith("/d")
