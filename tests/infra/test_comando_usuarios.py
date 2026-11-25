"""Comando `python -m seguimiento.usuarios` (RF-04), contra Postgres real."""

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.infra.modelos import Usuario
from seguimiento.usuarios import principal

pytestmark = pytest.mark.integracion
CLAVE = "clave-ficticia-1"  # dato de prueba


@pytest.fixture
def pedir_clave(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Reemplaza el pedido por teclado: devuelve las claves en orden (clave y repetición)."""
    respuestas: list[str] = []
    monkeypatch.setattr("seguimiento.usuarios.getpass", lambda _msg="": respuestas.pop(0))
    return respuestas


def _usuarios(engine: Engine) -> list[Usuario]:
    with Session(engine) as s:
        return list(s.scalars(select(Usuario)))


def test_crear_desactivar_y_cambiar_clave(
    engine: Engine, pedir_clave: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    pedir_clave += [CLAVE, CLAVE]
    assert principal(["crear", "maria"]) == 0
    assert [u.username for u in _usuarios(engine)] == ["maria"]
    assert CLAVE not in capsys.readouterr().out

    pedir_clave += ["otra-clave-nueva", "otra-clave-nueva"]
    assert principal(["cambiar-clave", "maria"]) == 0

    assert principal(["desactivar", "maria"]) == 0
    assert _usuarios(engine)[0].activo is False


def test_clave_corta_o_que_no_coincide_no_crea_nada(
    engine: Engine, pedir_clave: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    pedir_clave += ["123456789", "123456789"]
    assert principal(["crear", "maria"]) == 1
    assert "al menos 10" in capsys.readouterr().err
    pedir_clave += [CLAVE, "distinta-clave-1"]
    assert principal(["crear", "maria"]) == 1
    assert _usuarios(engine) == []


def test_usuario_inexistente_o_repetido(
    engine: Engine, pedir_clave: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert principal(["desactivar", "nadie"]) == 1
    pedir_clave += [CLAVE, CLAVE, CLAVE, CLAVE]
    assert principal(["crear", "maria"]) == 0
    assert principal(["crear", "Maria"]) == 1
    assert "Ya existe" in capsys.readouterr().err
