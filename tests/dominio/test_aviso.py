"""HU-13: texto y link del aviso de "salió" (RN-08, RN-09, RN-16). Solo datos ficticios."""

from datetime import time
from urllib.parse import parse_qs, urlsplit

import pytest

from seguimiento.dominio.aviso import (
    es_pendiente,
    motivo_no_avisable,
    nombre_para_aviso,
    texto_aviso,
    url_whatsapp,
)
from seguimiento.dominio.entidades import EstadoParada, EstadoRuta
from seguimiento.dominio.franja import calcular_franja

LINK = "https://seguimiento.ejemplo.test/s/TokenFicticio_123-abc"


@pytest.mark.parametrize(
    ("razon_social", "esperado"),
    [
        ("Particular Juana Ficticia", "Juana Ficticia"),
        ("PARTICULAR   Juana  Ficticia ", "Juana Ficticia"),
        ("Restaurante Ficticio SRL", "Restaurante Ficticio SRL"),
        ("Particularidades SA", "Particularidades SA"),  # no es el prefijo
        ("Particular ", None),
        ("", None),
        (None, None),
    ],
)
def test_nombre_sin_prefijo_particular(razon_social: str | None, esperado: str | None) -> None:
    assert nombre_para_aviso(razon_social) == esperado


def test_texto_aprobado_con_franja() -> None:
    texto = texto_aviso("Juana Ficticia", calcular_franja(time(9, 55)), LINK)
    assert texto == (
        "¡Hola Juana Ficticia! Tu pedido de Casa Gourmet ya salió. "
        "Llega hoy entre las 09:30 y las 11:30. Podés seguirlo acá: " + LINK
    )


def test_texto_sin_hora_y_sin_nombre() -> None:
    texto = texto_aviso(None, calcular_franja(None), LINK)
    assert texto.startswith("¡Hola! Tu pedido de Casa Gourmet ya salió")
    assert "Llega hoy durante el día." in texto


def test_el_texto_no_lleva_caracteres_fuera_del_plano_basico() -> None:
    """WhatsApp Desktop (Windows) rompe los emojis de 4 bytes que llegan por wa.me."""
    texto = texto_aviso("X", calcular_franja(time(9, 55)), LINK)
    assert all(ord(c) <= 0xFFFF for c in texto)


def test_el_link_va_al_final_sin_punto_pegado() -> None:
    assert texto_aviso("X", calcular_franja(None), LINK).endswith(LINK)


def test_url_whatsapp_del_criterio_de_aceptacion() -> None:
    texto = texto_aviso("Cliente", calcular_franja(time(9, 55)), LINK)
    url = url_whatsapp("1100000000", texto)
    assert url is not None
    partes = urlsplit(url)
    assert (partes.scheme, partes.netloc, partes.path) == ("https", "wa.me", "/5491100000000")
    assert parse_qs(partes.query)["text"] == [texto]
    assert " " not in url


@pytest.mark.parametrize("crudo", ["+54 9 11 0000-0201", "011 15 0000-0202", "1100000000"])
def test_url_whatsapp_normaliza_el_telefono(crudo: str) -> None:
    url = url_whatsapp(crudo, "hola")
    assert url is not None and url.startswith("https://wa.me/54911")


@pytest.mark.parametrize("crudo", [None, "", "11 5555", "1234"])
def test_url_whatsapp_sin_telefono_valido(crudo: str | None) -> None:
    assert url_whatsapp(crudo, "hola") is None


def test_el_texto_con_signos_se_codifica_entero() -> None:
    url = url_whatsapp("1100000000", "a&b=c #d ¿e?")
    assert url == "https://wa.me/5491100000000?text=a%26b%3Dc%20%23d%20%C2%BFe%3F"


BASE = {
    "estado_ruta": EstadoRuta.EN_CAMINO,
    "estado_parada": EstadoParada.EN_CAMINO,
    "telefono": "1100000000",
    "aviso_activo": True,
    "enviado": False,
}


@pytest.mark.parametrize("estado", [EstadoParada.EN_CAMINO, EstadoParada.LLEGANDO])
def test_pendiente_si_cumple_todo(estado: EstadoParada) -> None:
    assert es_pendiente(**{**BASE, "estado_parada": estado})
    assert motivo_no_avisable(**{**BASE, "estado_parada": estado}) is None


@pytest.mark.parametrize(
    ("cambio", "motivo"),
    [
        ({"estado_ruta": EstadoRuta.PROGRAMADA}, "La ruta todavía no salió o ya se cerró"),
        ({"estado_ruta": EstadoRuta.CERRADA}, "La ruta todavía no salió o ya se cerró"),
        ({"estado_parada": EstadoParada.ENTREGADA}, "La parada ya no está en camino"),
        ({"estado_parada": EstadoParada.NO_ENTREGADA}, "La parada ya no está en camino"),
        ({"estado_parada": EstadoParada.QUITADA}, "La parada ya no está en camino"),
        ({"telefono": None}, "La parada no tiene un teléfono válido"),
        ({"telefono": "11 5555"}, "La parada no tiene un teléfono válido"),
        ({"aviso_activo": False}, "El aviso de esta parada está desactivado"),
        ({"enviado": True}, "El aviso de esta parada ya se envió"),
    ],
)
def test_no_pendiente_y_por_que(cambio: dict[str, object], motivo: str) -> None:
    datos = {**BASE, **cambio}
    assert not es_pendiente(**datos)  # type: ignore[arg-type]
    assert motivo_no_avisable(**datos) == motivo  # type: ignore[arg-type]
