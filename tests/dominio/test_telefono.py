"""RN-09: teléfono válido. Todos los números son ficticios."""

import pytest

from seguimiento.dominio.telefono import normalizar_telefono, telefono_whatsapp


@pytest.mark.parametrize(
    ("crudo", "esperado"),
    [
        ("1100000001", "1100000001"),  # ya normalizado
        ("11 0000-0001", "1100000001"),  # separadores
        ("(011) 0000-0001", "1100000001"),  # 0 inicial
        ("011 15 0000-0001", "1100000001"),  # 0 + 15 (área de 2 dígitos)
        ("11 15 0000 0001", "1100000001"),  # 15 sin 0 inicial
        ("0221 15 400-0000", "2214000000"),  # área de 3 dígitos
        ("02302 15 400000", "2302400000"),  # área de 4 dígitos
        ("+54 9 11 0000-0001", "1100000001"),  # internacional con 9
        ("54 11 0000 0001", "1100000001"),  # 54 sin 9
        ("5491100000001", "1100000001"),
        ("+54 9 221 400-0000", "2214000000"),
        ("  1100000001  ", "1100000001"),
    ],
)
def test_normaliza_a_diez_digitos(crudo: str, esperado: str) -> None:
    assert normalizar_telefono(crudo) == esperado


@pytest.mark.parametrize(
    "crudo",
    [
        None,
        "",
        "   ",
        "sin teléfono",
        "0000000",  # muy corto
        "110000000",  # 9 dígitos
        "11000000012",  # 11 dígitos
        "5491100000",  # corto después de quitar prefijos
        "110000000123456",  # largo
    ],
)
def test_invalido_devuelve_none(crudo: str | None) -> None:
    assert normalizar_telefono(crudo) is None


def test_whatsapp_antepone_549() -> None:
    assert telefono_whatsapp("011 15 0000-0001") == "5491100000001"
    assert telefono_whatsapp("1100000001") == "5491100000001"


def test_whatsapp_invalido_devuelve_none() -> None:
    assert telefono_whatsapp("12345") is None
    assert telefono_whatsapp(None) is None
