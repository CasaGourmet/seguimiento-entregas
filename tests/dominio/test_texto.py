import pytest

from seguimiento.dominio.texto import normalizar


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("María", "maria"),
        ("  Ana   PÉREZ ", "ana perez"),
        ("Sergio", "sergio"),
        ("", ""),
        ("Ñandú", "nandu"),
    ],
)
def test_normalizar(entrada: str, esperado: str) -> None:
    assert normalizar(entrada) == esperado
