"""HU-14: reglas de la página del cliente (RN-14, RN-15, §10.1). Sin base de datos."""

from dataclasses import fields
from datetime import UTC, date, datetime, time, timedelta

import pytest

from seguimiento.dominio.entidades import EstadoParada
from seguimiento.dominio.seguimiento import (
    ESTADOS_FINALES,
    TEXTO_CLIENTE,
    VistaCliente,
    seguimiento_vigente,
    url_seguimiento,
    vencimiento_seguimiento,
    vista_cliente,
)
from seguimiento.dominio.tiempo import ART

RUTA = date(2026, 11, 24)
ENTREGO = datetime(2026, 11, 24, 14, 10, tzinfo=UTC)  # 11:10 ART


def _vista(estado: EstadoParada, **otros: object) -> VistaCliente:
    datos: dict[str, object] = {
        "comprobante": "FA9999-00000001",
        "localidad": "Pilar",
        "fecha_ruta": RUTA,
        "estado": estado,
        "hora_aprox": time(10, 50),
        "ultimo_cambio": ENTREGO,
    }
    datos.update(otros)
    return vista_cliente(**datos)  # type: ignore[arg-type]


def test_cada_estado_tiene_su_texto_para_el_cliente() -> None:
    assert set(TEXTO_CLIENTE) == set(EstadoParada)
    assert TEXTO_CLIENTE[EstadoParada.EN_CAMINO] == "Tu pedido salió"
    assert TEXTO_CLIENTE[EstadoParada.LLEGANDO] == "Tu pedido está llegando, sos la próxima entrega"
    assert TEXTO_CLIENTE[EstadoParada.ENTREGADA] == "Entregado"


def test_no_entregada_muestra_el_mensaje_generico_y_nunca_el_motivo() -> None:
    vista = _vista(EstadoParada.NO_ENTREGADA)
    assert vista.estado_texto == "Hubo un problema con la entrega. Te vamos a contactar."


def test_la_vista_solo_tiene_los_campos_permitidos() -> None:
    # RN-14: si alguien agrega un campo, esta prueba obliga a revisar que se pueda mostrar.
    assert {f.name for f in fields(VistaCliente)} == {
        "comprobante", "localidad", "fecha", "estado", "estado_texto", "franja", "actualizado",
        "final",
    }  # fmt: skip


def test_franja_segun_rn10_mientras_se_espera() -> None:
    assert _vista(EstadoParada.EN_CAMINO).franja == "entre las 10:30 y las 12:30"
    assert _vista(EstadoParada.LLEGANDO, hora_aprox=None).franja == "durante el día"


@pytest.mark.parametrize("estado", sorted(ESTADOS_FINALES))
def test_sin_franja_cuando_ya_termino(estado: EstadoParada) -> None:
    vista = _vista(estado)
    assert vista.franja is None
    assert vista.final is True


def test_fecha_y_hora_del_ultimo_cambio_en_hora_argentina() -> None:
    vista = _vista(EstadoParada.ENTREGADA)
    assert vista.fecha == "24/11/2026"
    assert vista.actualizado == "11:10"


def test_si_el_ultimo_cambio_fue_otro_dia_lleva_la_fecha() -> None:
    otro_dia = datetime(2026, 11, 25, 13, 0, tzinfo=UTC)
    assert _vista(EstadoParada.ENTREGADA, ultimo_cambio=otro_dia).actualizado == "25/11/2026 10:00"


def test_sin_eventos_no_muestra_hora_y_localidad_vacia_se_omite() -> None:
    vista = _vista(EstadoParada.EN_CAMINO, ultimo_cambio=None, localidad="  ")
    assert vista.actualizado is None
    assert vista.localidad is None


ABIERTAS = [EstadoParada.PROGRAMADA, EstadoParada.EN_CAMINO, EstadoParada.LLEGANDO]


@pytest.mark.parametrize("estado", ABIERTAS)
def test_abierta_vence_3_dias_despues_del_dia_de_la_ruta(estado: EstadoParada) -> None:
    """RN-22: el link ahora sale desde el día anterior; abierta tampoco vive para siempre."""
    fin_del_dia = datetime(2026, 11, 24, 23, 59, 59, tzinfo=ART)
    assert vencimiento_seguimiento(estado, ENTREGO, RUTA) == fin_del_dia + timedelta(days=3)


@pytest.mark.parametrize("estado", ABIERTAS)
def test_abierta_sirve_desde_el_dia_anterior_hasta_3_dias_despues(estado: EstadoParada) -> None:
    vence = vencimiento_seguimiento(estado, None, RUTA)
    dia_anterior = datetime(2026, 11, 23, 18, 0, tzinfo=ART)
    assert seguimiento_vigente(None, vence, dia_anterior)
    assert seguimiento_vigente(None, vence, datetime(2026, 11, 27, 23, 0, tzinfo=ART))
    assert not seguimiento_vigente(None, vence, datetime(2026, 11, 28, 0, 1, tzinfo=ART))


def test_en_preparacion_sin_franja_y_con_su_texto() -> None:
    vista = _vista(EstadoParada.PROGRAMADA)
    assert vista.estado_texto == "Tu pedido está en preparación"
    assert vista.franja is None  # el horario de la hoja todavía puede cambiar (RN-22)
    assert vista.fecha == "24/11/2026"
    assert not vista.final


def test_en_camino_sigue_mostrando_la_franja() -> None:
    assert _vista(EstadoParada.EN_CAMINO).franja is not None


@pytest.mark.parametrize("estado", sorted(ESTADOS_FINALES))
def test_vence_3_dias_despues_del_estado_final(estado: EstadoParada) -> None:
    assert vencimiento_seguimiento(estado, ENTREGO, RUTA) == ENTREGO + timedelta(days=3)


def test_sin_evento_cuenta_desde_el_fin_del_dia_de_la_ruta() -> None:
    vence = vencimiento_seguimiento(EstadoParada.ENTREGADA, None, RUTA)
    assert vence == datetime(2026, 11, 28, 2, 59, 59, tzinfo=UTC)  # 27/11 23:59:59 ART


def test_vigencia_hasta_el_ultimo_segundo_y_revocado() -> None:
    vence = ENTREGO + timedelta(days=3)
    assert seguimiento_vigente(None, vence, vence)
    assert not seguimiento_vigente(None, vence, vence + timedelta(seconds=1))
    assert seguimiento_vigente(None, None, ENTREGO)
    assert not seguimiento_vigente(ENTREGO, None, ENTREGO)


def test_url_del_cliente() -> None:
    assert url_seguimiento("https://x.test/", "abc") == "https://x.test/s/abc"
