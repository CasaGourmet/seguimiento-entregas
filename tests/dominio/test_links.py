"""HU-06: reglas puras del link del repartidor (RN-15, RN-17, CU-06)."""

import base64
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

from seguimiento.dominio.links import (
    generar_token,
    link_vigente,
    texto_repartidor,
    url_repartidor,
    url_whatsapp,
    vencimiento_repartidor,
)


def test_token_tiene_al_menos_128_bits_en_base64url() -> None:
    token = generar_token()
    assert len(token) >= 22
    relleno = "=" * (-len(token) % 4)
    assert len(base64.urlsafe_b64decode(token + relleno)) * 8 >= 128
    assert all(c.isalnum() or c in "-_" for c in token)


def test_los_tokens_no_se_repiten() -> None:
    assert len({generar_token() for _ in range(1000)}) == 1000


def test_vence_a_las_2359_59_art_del_dia_de_la_ruta() -> None:
    # 23:59:59 ART (UTC-3) del 24/11 son las 02:59:59 UTC del 25/11.
    assert vencimiento_repartidor(date(2026, 11, 24)) == datetime(
        2026, 11, 25, 2, 59, 59, tzinfo=UTC
    )


def test_vigente_hasta_el_ultimo_segundo_y_no_despues() -> None:
    vence = vencimiento_repartidor(date(2026, 11, 24))
    assert link_vigente(vence, None, vence)
    assert not link_vigente(vence, None, vence + timedelta(seconds=1))


def test_un_link_revocado_no_esta_vigente_aunque_no_haya_vencido() -> None:
    vence = vencimiento_repartidor(date(2026, 11, 24))
    ahora = vence - timedelta(hours=5)
    assert not link_vigente(vence, ahora - timedelta(minutes=1), ahora)
    assert not link_vigente(vence, ahora, ahora)  # revocado en este mismo instante


def test_texto_del_repartidor_es_el_aprobado_en_rn_17() -> None:
    texto = texto_repartidor("Repartidor Uno", 5, "https://ejemplo.test/r/abc")
    assert texto == (
        "Hola Repartidor Uno, esta es tu ruta de hoy (5 entregas): https://ejemplo.test/r/abc. "
        "Tocá Entregado o No entregado en cada parada. Si te quedás sin señal, igual funciona."
    )


def test_texto_con_una_sola_entrega_va_en_singular() -> None:
    assert "(1 entrega)" in texto_repartidor("Repartidor Uno", 1, "https://ejemplo.test/r/abc")


def test_url_repartidor_une_base_y_token_sin_barras_de_mas() -> None:
    assert url_repartidor("https://ejemplo.test/", "tok") == "https://ejemplo.test/r/tok"
    assert url_repartidor("https://ejemplo.test", "tok") == "https://ejemplo.test/r/tok"


def test_whatsapp_abre_whatsapp_web_sin_numero_y_con_el_texto_codificado() -> None:
    texto = "Hola Ñandú, ¿cómo va? & más: tocá"
    url = url_whatsapp(texto)
    partes = urlsplit(url)
    assert (partes.scheme, partes.netloc, partes.path) == ("https", "web.whatsapp.com", "/send")
    assert "phone" not in parse_qs(partes.query)
    assert parse_qs(partes.query)["text"] == [texto]
