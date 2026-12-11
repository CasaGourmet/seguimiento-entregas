"""HU-08: textos y enlaces de la vista del repartidor (SRS RF-16, RF-21, RF-21 bis)."""

from urllib.parse import parse_qs, urlsplit

import pytest

from seguimiento.dominio.entidades import EstadoParada, FormaPago
from seguimiento.dominio.vista_repartidor import (
    MAX_LARGO_URL_MAPS,
    MAX_PARADAS_MAPS,
    cobrar_efectivo,
    destino_maps,
    puede_entregar,
    url_maps,
    url_telefono,
)


def _destino(url: str) -> str:
    return parse_qs(urlsplit(url).query)["destination"][0]


def test_maps_navega_hacia_direccion_localidad_buenos_aires_argentina() -> None:
    url = url_maps("Av. Corrientes 1234", "Olivos")
    partes = urlsplit(url)
    assert (partes.scheme, partes.netloc, partes.path) == ("https", "www.google.com", "/maps/dir/")
    assert _destino(url) == "Av. Corrientes 1234, Olivos, Buenos Aires, Argentina"
    assert parse_qs(partes.query)["api"] == ["1"]


def test_maps_codifica_acentos_y_signos_que_romperian_el_enlace() -> None:
    url = url_maps("Camino de la Ñandú #5 & 6", "Béccar")
    assert " " not in url
    assert "&6" not in url
    assert _destino(url) == "Camino de la Ñandú #5 & 6, Béccar, Buenos Aires, Argentina"


def test_maps_sin_localidad_usa_solo_la_direccion() -> None:
    assert _destino(url_maps("Calle Falsa 123", None)) == "Calle Falsa 123, Buenos Aires, Argentina"
    assert _destino(url_maps("Calle Falsa 123", "  ")) == "Calle Falsa 123, Buenos Aires, Argentina"


@pytest.mark.parametrize("direccion", [None, "", "   "])
def test_maps_sin_direccion_no_hay_enlace(direccion: str | None) -> None:
    assert url_maps(direccion, "Olivos") is None


@pytest.mark.parametrize(
    ("crudo", "esperado"),
    [
        ("11 5555-0000", "tel:+541155550000"),
        ("(011) 15-5555-0000", "tel:+541155550000"),
        ("+54 9 11 5555 0000", "tel:+541155550000"),
        ("4444-5555", "tel:44445555"),  # sin código de área: igual se puede tocar para llamar
        ("sin dato", None),
        ("", None),
        (None, None),
        ("123", None),
    ],
)
def test_telefono_se_toca_para_llamar(crudo: str | None, esperado: str | None) -> None:
    assert url_telefono(crudo) == esperado


@pytest.mark.parametrize(
    ("estado", "esperado"),
    [
        (EstadoParada.PROGRAMADA, True),
        (EstadoParada.EN_CAMINO, True),
        (EstadoParada.LLEGANDO, True),
        (EstadoParada.ENTREGADA, False),
        (EstadoParada.NO_ENTREGADA, False),
        (EstadoParada.QUITADA, False),
    ],
)
def test_cobrar_efectivo_solo_en_paradas_abiertas_de_efectivo(
    estado: EstadoParada, esperado: bool
) -> None:
    assert cobrar_efectivo(FormaPago.EFECTIVO, estado) is esperado


@pytest.mark.parametrize("pago", [FormaPago.TRANSFERENCIA, FormaPago.ABONADO, FormaPago.SIN_DATO])
def test_cobrar_efectivo_no_aparece_si_no_es_efectivo(pago: FormaPago) -> None:
    assert cobrar_efectivo(pago, EstadoParada.LLEGANDO) is False


@pytest.mark.parametrize(
    ("estado", "esperado"),
    [
        (EstadoParada.PROGRAMADA, True),  # la primera entrega hace salir la ruta (HU-04)
        (EstadoParada.EN_CAMINO, True),
        (EstadoParada.LLEGANDO, True),
        (EstadoParada.ENTREGADA, False),
        (EstadoParada.NO_ENTREGADA, False),
        (EstadoParada.QUITADA, False),
    ],
)
def test_entregado_solo_en_paradas_abiertas(estado: EstadoParada, esperado: bool) -> None:
    assert puede_entregar(estado) is esperado


def test_maps_no_repite_la_localidad_que_ya_esta_en_la_direccion() -> None:
    assert _destino(url_maps("Calle Inventada 10, Don Inventado", "Don Inventado")) == (
        "Calle Inventada 10, Don Inventado, Buenos Aires, Argentina"
    )
    assert _destino(url_maps("Calle Inventada 10 - Martínez", "Martínez")) == (
        "Calle Inventada 10, Martínez, Buenos Aires, Argentina"
    )


def test_el_destino_para_maps_es_el_mismo_que_usa_como_llegar() -> None:
    assert (
        destino_maps("Calle Falsa 123", "Olivos")
        == "Calle Falsa 123, Olivos, Buenos Aires, Argentina"
    )
    assert _destino(url_maps("Calle Falsa 123", "Olivos")) == destino_maps(
        "Calle Falsa 123", "Olivos"
    )
    assert destino_maps(" ", "Olivos") is None


def test_limites_de_google_maps_9_intermedias_mas_destino_y_2048_caracteres() -> None:
    assert MAX_PARADAS_MAPS == 10
    assert MAX_LARGO_URL_MAPS == 2048


@pytest.mark.parametrize(
    ("direccion", "localidad", "esperado"),
    [
        # Hoja real del 11/12/2026 (calle cambiada): con el "9° A" Maps eligió otra calle.
        ("Calle Inventada 5245, 9° A - CABA", "CABA", "Calle Inventada 5245"),
        ("Calle Inventada 1713, piso 3 - CABA", "CABA", "Calle Inventada 1713"),
        ("Calle Inventada 648, 12° A o B - CABA", "CABA", "Calle Inventada 648"),
        ("Calle Inventada 1740, Dpto. 8 - CABA", "CABA", "Calle Inventada 1740"),
        ("Calle Inventada 2370 8º D - CABA", "CABA", "Calle Inventada 2370"),
        ("Calle Inventada 10, depto 4B", None, "Calle Inventada 10"),
        ("Calle Inventada 10, PB", None, "Calle Inventada 10"),
        ("Calle Inventada 10, Lote 12", None, "Calle Inventada 10"),
    ],
)
def test_maps_no_lleva_piso_ni_departamento(
    direccion: str, localidad: str | None, esperado: str
) -> None:
    destino = destino_maps(direccion, localidad)
    assert destino is not None
    assert destino.split(", ")[0] == esperado


def test_maps_conserva_barrio_y_lugar_pero_no_la_unidad_funcional() -> None:
    assert destino_maps("Calle Inventada 4901, Bº Barrio Ficticio UF 191 - Pilar", "Pilar") == (
        "Calle Inventada 4901, Bº Barrio Ficticio, Pilar, Buenos Aires, Argentina"
    )
    assert destino_maps("Calle Inventada 105, Al Lugar - Olivos", "Olivos") == (
        "Calle Inventada 105, Al Lugar, Olivos, Buenos Aires, Argentina"
    )
    assert destino_maps("Calle Inventada 3100 (Local Ficticio) - CABA", "CABA") == (
        "Calle Inventada 3100 (Local Ficticio), Ciudad Autónoma de Buenos Aires, Argentina"
    )


def test_maps_no_corta_calles_que_empiezan_como_una_unidad() -> None:
    assert destino_maps("Ufano 12", "Olivos") == "Ufano 12, Olivos, Buenos Aires, Argentina"
    assert destino_maps("Pisco 30", None) == "Pisco 30, Buenos Aires, Argentina"


@pytest.mark.parametrize(
    "caba", ["CABA", "C.A.B.A.", "Capital Federal", "capital", "Ciudad Autónoma de Buenos Aires"]
)
def test_maps_escribe_caba_como_ciudad_autonoma_sin_provincia(caba: str) -> None:
    assert destino_maps("Calle Falsa 123", caba) == (
        "Calle Falsa 123, Ciudad Autónoma de Buenos Aires, Argentina"
    )
