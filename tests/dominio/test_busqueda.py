"""HU-15: reglas puras de la búsqueda (CU-08, RF-27). Datos ficticios."""

from datetime import date

import pytest

from seguimiento.dominio.busqueda import (
    coincide,
    consulta_valida,
    primera_fecha,
    texto_cambios,
)

NOMBRE = "Particular María Ficticia"
TELEFONO = "1100000001"
COMPROBANTE = "FB0010-00009001"


def encuentra(consulta: str) -> bool:
    return coincide(consulta, NOMBRE, TELEFONO, COMPROBANTE)


@pytest.mark.parametrize("texto", [None, "", "  ", "ab", " a b ", "x "])
def test_menos_de_3_caracteres_no_es_una_consulta(texto: str | None) -> None:
    assert consulta_valida(texto) is None


def test_la_consulta_se_limpia_de_espacios() -> None:
    assert consulta_valida("  maria   fic ") == "maria fic"
    assert consulta_valida("abc") == "abc"


def test_maria_encuentra_maria_con_tilde() -> None:
    assert encuentra("maria")
    assert encuentra("MARÍA")
    assert encuentra("mari")  # coincidencia parcial
    assert encuentra("maria ficticia")


def test_el_nombre_sin_tilde_tambien_se_encuentra_con_tilde() -> None:
    assert coincide("maría", "Maria Ficticia", None, "FB0010-00000001")


def test_el_telefono_se_busca_por_digitos() -> None:
    assert encuentra("0000001")  # criterio de aceptación de HU-15
    assert encuentra("11 0000-0001")
    assert encuentra("+54 9 11 0000 0001")
    assert not encuentra("0000002")


def test_una_consulta_con_letras_no_se_compara_con_telefonos() -> None:
    assert not coincide("juan 0000001", "Particular Otro", TELEFONO, "FB0010-00000002")


def test_el_comprobante_se_encuentra_con_o_sin_guion() -> None:
    assert encuentra("FB0010-00009001")
    assert encuentra("fb0010-00009001")
    assert encuentra("FB001000009001")
    assert encuentra("00009001")
    assert not encuentra("FB0010-00009002")


def test_sin_nombre_ni_telefono_solo_queda_el_comprobante() -> None:
    assert coincide("9001", None, None, COMPROBANTE)
    assert not coincide("maria", None, None, COMPROBANTE)


def test_nada_coincide_con_otra_cosa() -> None:
    assert not encuentra("pedro")


def test_la_ventana_son_60_dias() -> None:
    assert primera_fecha(date(2026, 11, 19)) == date(2026, 9, 20)


def test_los_cambios_de_datos_se_leen_en_castellano() -> None:
    assert texto_cambios(["direccion", "forma_pago"]) == "Cambió: dirección, forma de pago"
    assert texto_cambios([]) is None
    assert texto_cambios(None) is None
    assert texto_cambios("direccion") is None
