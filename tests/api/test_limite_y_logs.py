"""HU-06 (RNF-17, RNF-18): tope de peticiones por IP y token fuera de los logs."""

import logging
import sys

import pytest

from seguimiento.api.limite import LimitadorPorIp, ip_desde
from seguimiento.api.logs import FiltroTokens


class Reloj:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_deja_pasar_60_por_minuto_y_corta_la_61() -> None:
    reloj = Reloj()
    limitador = LimitadorPorIp(60, 60.0, reloj)
    assert all(limitador.permitir("1.1.1.1") for _ in range(60))
    assert not limitador.permitir("1.1.1.1")


def test_cada_ip_tiene_su_propio_tope() -> None:
    limitador = LimitadorPorIp(2, 60.0, Reloj())
    assert limitador.permitir("1.1.1.1") and limitador.permitir("1.1.1.1")
    assert not limitador.permitir("1.1.1.1")
    assert limitador.permitir("2.2.2.2")


def test_se_libera_cuando_pasa_la_ventana() -> None:
    reloj = Reloj()
    limitador = LimitadorPorIp(2, 60.0, reloj)
    limitador.permitir("1.1.1.1")
    limitador.permitir("1.1.1.1")
    assert not limitador.permitir("1.1.1.1")
    reloj.t += 60.1
    assert limitador.permitir("1.1.1.1")


def test_los_rechazados_no_estiran_el_castigo() -> None:
    reloj = Reloj()
    limitador = LimitadorPorIp(1, 60.0, reloj)
    limitador.permitir("1.1.1.1")
    for _ in range(50):
        reloj.t += 1
        assert not limitador.permitir("1.1.1.1")
    reloj.t += 11
    assert limitador.permitir("1.1.1.1")


def test_sin_proxy_se_ignora_x_forwarded_for_porque_lo_puede_inventar_cualquiera() -> None:
    assert ip_desde("9.9.9.9", "10.0.0.5", saltos_de_confianza=0) == "10.0.0.5"


def test_con_un_proxy_se_toma_la_ultima_entrada_que_agrego_el_proxy() -> None:
    # El cliente mandó "6.6.6.6" para disfrazarse; el proxy agregó la IP real al final.
    assert ip_desde("6.6.6.6, 203.0.113.7", "10.0.0.5", saltos_de_confianza=1) == "203.0.113.7"
    assert ip_desde("203.0.113.7", "10.0.0.5", saltos_de_confianza=1) == "203.0.113.7"


def test_si_falta_la_cabecera_se_usa_la_ip_de_la_conexion() -> None:
    assert ip_desde(None, "10.0.0.5", saltos_de_confianza=1) == "10.0.0.5"


@pytest.mark.parametrize(
    "ruta",
    [
        "/r/AbCdEfGhIjKlMnOpQrStUv",
        "/api/repartidor/AbCdEfGhIjKlMnOpQrStUv/ruta",
        "/api/repartidor/AbCdEfGhIjKlMnOpQrStUv",
        "/s/AbCdEfGhIjKlMnOpQrStUv",  # HU-14: página del cliente
        "/api/seguimiento/AbCdEfGhIjKlMnOpQrStUv",
    ],
)
def test_el_filtro_tapa_el_token_en_el_log_de_acceso(ruta: str) -> None:
    registro = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5555", "GET", ruta, "1.1", 200), None,
    )  # fmt: skip
    assert FiltroTokens().filter(registro) is True
    texto = registro.getMessage()
    assert "AbCdEfGhIjKlMnOpQrStUv" not in texto
    assert "***" in texto


def test_el_filtro_no_toca_otras_rutas() -> None:
    registro = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5555", "GET", "/api/paradas/12/historial", "1.1", 200), None,
    )  # fmt: skip
    FiltroTokens().filter(registro)
    assert "/api/paradas/12/historial" in registro.getMessage()


def test_el_filtro_deja_solo_el_tipo_de_un_error_con_datos_de_clientes() -> None:
    """RNF-25: el mensaje de un error de base trae los valores de la fila (datos ficticios)."""
    try:
        raise ValueError("duplicate key (nombre)=(Cliente Ficticio Secreto) telefono 1155550001")
    except ValueError:
        registro = logging.LogRecord(
            "uvicorn.error", logging.ERROR, "", 0, "Exception in ASGI application", (),
            sys.exc_info(),
        )  # fmt: skip
    assert FiltroTokens().filter(registro) is True
    texto = logging.Formatter("%(message)s").format(registro)
    assert "Cliente Ficticio Secreto" not in texto
    assert "1155550001" not in texto
    assert "ValueError" in texto
