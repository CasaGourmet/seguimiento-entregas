"""HU-13: texto y link del aviso de "salió" (RN-08, RN-09, RN-16). Solo datos ficticios."""

from datetime import date, time
from urllib.parse import parse_qs, urlsplit

import pytest

from seguimiento.dominio.aviso import (
    TipoAviso,
    cuando_se_entrega,
    es_pendiente,
    motivo_no_avisable,
    nombre_para_aviso,
    texto_aviso,
    texto_aviso_preparacion,
    tipo_de_aviso,
    tipo_de_mensaje,
    url_whatsapp,
)
from seguimiento.dominio.entidades import EstadoParada, EstadoRuta
from seguimiento.dominio.franja import calcular_franja
from seguimiento.dominio.tipo_cliente import TipoCliente

LINK = "https://seguimiento.ejemplo.test/s/TokenFicticio_123-abc"
PIE_LOGISTICA = (
    "\n\n🤖 Aviso automático de Logística de Casa Gourmet. Por favor, no respondas a este chat."
    "\n\nSi tenés alguna consulta, comunicate al +54 9 11 5016-2191."
)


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
    texto = texto_aviso(
        "Juana Ficticia", calcular_franja(time(9, 55)), LINK, tipo_cliente=TipoCliente.PARTICULAR
    )
    assert texto == (
        "¡Hola Juana Ficticia! Tu pedido de Casa Gourmet ya salió. "
        f"Llega hoy entre las 09:30 y las 11:30. Podés seguirlo acá: {LINK}{PIE_LOGISTICA}"
    )


def test_texto_sin_hora_y_sin_nombre() -> None:
    texto = texto_aviso(None, calcular_franja(None), LINK, tipo_cliente=None)
    assert texto.startswith("¡Hola! Tu pedido de Casa Gourmet ya salió")
    assert "Llega hoy durante el día." in texto


def test_el_link_termina_antes_del_pie_sin_punto_pegado() -> None:
    texto = texto_aviso("X", calcular_franja(None), LINK, tipo_cliente=None)
    assert texto.split("\n\n", 1)[0].endswith(LINK)


def test_url_whatsapp_del_criterio_de_aceptacion() -> None:
    texto = texto_aviso("Cliente", calcular_franja(time(9, 55)), LINK, tipo_cliente=None)
    url = url_whatsapp("1100000000", texto)
    assert url is not None
    partes = urlsplit(url)
    assert (partes.scheme, partes.netloc, partes.path) == ("https", "web.whatsapp.com", "/send")
    assert parse_qs(partes.query)["phone"] == ["5491100000000"]
    assert parse_qs(partes.query)["text"] == [texto]
    assert " " not in url


@pytest.mark.parametrize("crudo", ["+54 9 11 0000-0201", "011 15 0000-0202", "1100000000"])
def test_url_whatsapp_normaliza_el_telefono(crudo: str) -> None:
    url = url_whatsapp(crudo, "hola")
    assert url is not None and url.startswith("https://web.whatsapp.com/send?phone=54911")


@pytest.mark.parametrize("crudo", [None, "", "11 5555", "1234"])
def test_url_whatsapp_sin_telefono_valido(crudo: str | None) -> None:
    assert url_whatsapp(crudo, "hola") is None


def test_el_texto_con_signos_se_codifica_entero() -> None:
    url = url_whatsapp("1100000000", "a&b=c #d ¿e?")
    assert url == (
        "https://web.whatsapp.com/send?phone=5491100000000&text=a%26b%3Dc%20%23d%20%C2%BFe%3F"
    )


def test_el_aviso_no_pasa_por_wa_me_para_no_abrir_whatsapp_desktop() -> None:
    """wa.me abre la app de la PC (WhatsApp Desktop), que no es el WhatsApp de la empresa."""
    url = url_whatsapp("1100000000", "hola")
    assert url is not None and "wa.me" not in url


HOY = date(2026, 12, 3)  # jueves
MANANA = date(2026, 12, 4)

BASE = {
    "estado_ruta": EstadoRuta.EN_CAMINO,
    "estado_parada": EstadoParada.EN_CAMINO,
    "telefono": "1100000000",
    "aviso_activo": True,
    "enviado": False,
    "fecha_ruta": HOY,
    "hoy": HOY,
}
PREPARACION = {
    **BASE,
    "estado_ruta": EstadoRuta.PROGRAMADA,
    "estado_parada": EstadoParada.PROGRAMADA,
    "fecha_ruta": MANANA,
}


@pytest.mark.parametrize("estado", [EstadoParada.EN_CAMINO, EstadoParada.LLEGANDO])
def test_pendiente_si_cumple_todo(estado: EstadoParada) -> None:
    assert es_pendiente(**{**BASE, "estado_parada": estado})
    assert motivo_no_avisable(**{**BASE, "estado_parada": estado}) is None


@pytest.mark.parametrize("fecha", [HOY, MANANA, date(2026, 12, 7)])
def test_con_la_ruta_sin_salir_se_avisa_la_preparacion(fecha: date) -> None:
    """RN-22: la hoja se carga el día anterior (o temprano) y ya se puede mandar el link."""
    assert es_pendiente(**{**PREPARACION, "fecha_ruta": fecha})


def test_tipo_de_aviso_segun_la_ruta() -> None:
    assert tipo_de_aviso(EstadoRuta.PROGRAMADA) is TipoAviso.PREPARACION
    assert tipo_de_aviso(EstadoRuta.EN_CAMINO) is TipoAviso.SALIO
    assert tipo_de_aviso(EstadoRuta.CERRADA) is None


@pytest.mark.parametrize(
    ("cambio", "motivo"),
    [
        ({"estado_ruta": EstadoRuta.CERRADA}, "La ruta ya se cerró"),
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


@pytest.mark.parametrize(
    ("cambio", "motivo"),
    [
        ({"fecha_ruta": date(2026, 12, 2)}, "La ruta es de un día que ya pasó"),
        ({"estado_parada": EstadoParada.QUITADA}, "La parada ya no está programada"),
        ({"telefono": None}, "La parada no tiene un teléfono válido"),
        ({"aviso_activo": False}, "El aviso de esta parada está desactivado"),
        # Ya recibió el de preparación: cuando la ruta sale, no recibe el de "salió" (RN-22).
        ({"enviado": True}, "El aviso de esta parada ya se envió"),
        ({"enviado": True, "estado_ruta": EstadoRuta.EN_CAMINO,
          "estado_parada": EstadoParada.EN_CAMINO}, "El aviso de esta parada ya se envió"),
    ],
)  # fmt: skip
def test_preparacion_no_pendiente_y_por_que(cambio: dict[str, object], motivo: str) -> None:
    datos = {**PREPARACION, **cambio}
    assert not es_pendiente(**datos)  # type: ignore[arg-type]
    assert motivo_no_avisable(**datos) == motivo  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("fecha", "texto"),
    [
        (HOY, "hoy"),
        (MANANA, "mañana, viernes 04/12"),
        (date(2026, 12, 7), "el lunes 07/12"),
        (date(2026, 12, 6), "el domingo 06/12"),
    ],
)
def test_cuando_se_entrega(fecha: date, texto: str) -> None:
    assert cuando_se_entrega(fecha, HOY) == texto


def test_texto_de_preparacion() -> None:
    texto = texto_aviso_preparacion(
        "Juana Ficticia", MANANA, HOY, LINK, tipo_cliente=TipoCliente.CONSUMIDOR_FINAL
    )
    assert texto == (
        "¡Hola Juana Ficticia! Tu pedido de Casa Gourmet está en preparación y lo entregamos "
        f"mañana, viernes 04/12. Acá vas a ver cuándo sale y cuándo llega: {LINK}"
        f"{PIE_LOGISTICA}"
    )


def test_texto_de_preparacion_sin_nombre_ni_horario() -> None:
    texto = texto_aviso_preparacion(None, HOY, HOY, LINK, tipo_cliente=None)
    assert texto.startswith("¡Hola! Tu pedido de Casa Gourmet está en preparación")
    assert "entre las" not in texto and "durante el día" not in texto
    assert texto.split("\n\n", 1)[0].endswith(LINK)


@pytest.mark.parametrize(
    ("tipo_cliente", "numero"),
    [
        (TipoCliente.PARTICULAR, "+54 9 11 5016-2191"),
        (TipoCliente.CONSUMIDOR_FINAL, "+54 9 11 5016-2191"),
        (TipoCliente.MAYORISTA, "+54 9 11 5610-2677"),
        (TipoCliente.REVENDEDOR, "+54 9 11 5610-2677"),
        (None, "+54 9 11 5610-2677"),
    ],
)
def test_contacto_de_consultas_en_ambos_avisos(
    tipo_cliente: TipoCliente | None, numero: str
) -> None:
    aviso = texto_aviso(None, calcular_franja(None), LINK, tipo_cliente=tipo_cliente)
    preparacion = texto_aviso_preparacion(None, HOY, HOY, LINK, tipo_cliente=tipo_cliente)
    esperado = f"Si tenés alguna consulta, comunicate al {numero}."
    assert aviso.endswith(esperado)
    assert preparacion.endswith(esperado)


@pytest.mark.parametrize(
    ("ruta", "parada", "fecha", "esperado"),
    [
        (EstadoRuta.PROGRAMADA, EstadoParada.PROGRAMADA, MANANA, TipoAviso.PREPARACION),
        (EstadoRuta.PROGRAMADA, EstadoParada.PROGRAMADA, HOY, TipoAviso.PREPARACION),
        (EstadoRuta.PROGRAMADA, EstadoParada.PROGRAMADA, date(2026, 11, 1), None),
        (EstadoRuta.EN_CAMINO, EstadoParada.EN_CAMINO, HOY, TipoAviso.SALIO),
        (EstadoRuta.EN_CAMINO, EstadoParada.LLEGANDO, HOY, TipoAviso.SALIO),
        (EstadoRuta.EN_CAMINO, EstadoParada.ENTREGADA, HOY, None),
        (EstadoRuta.EN_CAMINO, EstadoParada.NO_ENTREGADA, HOY, None),
        (EstadoRuta.CERRADA, EstadoParada.ENTREGADA, HOY, None),
    ],
)
def test_tipo_de_mensaje_para_copiar_a_mano(
    ruta: EstadoRuta, parada: EstadoParada, fecha: date, esperado: TipoAviso | None
) -> None:
    """Igual que el aviso, pero sin mirar teléfono, si está activo ni si ya se mandó."""
    assert tipo_de_mensaje(ruta, parada, fecha, HOY) is esperado
