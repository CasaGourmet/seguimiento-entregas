"""Reglas de acceso al panel (RF-02, RF-03, RF-04), sin base de datos ni servidor."""

from datetime import UTC, datetime, timedelta

import pytest

from seguimiento.dominio.acceso import (
    DURACION_SESION,
    ESPERA_BLOQUEO,
    INTENTOS_PERMITIDOS,
    ContrasenaInvalida,
    Intentos,
    bloqueado,
    contrasena_valida,
    registrar_exito,
    registrar_fallo,
    sesion_vigente,
)

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def test_constantes_del_srs() -> None:
    assert INTENTOS_PERMITIDOS == 5
    assert timedelta(minutes=15) == ESPERA_BLOQUEO
    assert timedelta(hours=12) == DURACION_SESION


def test_clave_de_10_caracteres_se_acepta_y_de_9_se_rechaza() -> None:
    contrasena_valida("a" * 10)
    with pytest.raises(ContrasenaInvalida):
        contrasena_valida("a" * 9)


def test_la_clave_vacia_o_solo_espacios_se_rechaza() -> None:
    with pytest.raises(ContrasenaInvalida):
        contrasena_valida(" " * 12)


def test_cuatro_fallos_no_bloquean() -> None:
    estado = Intentos(0, None)
    for i in range(4):
        estado = registrar_fallo(estado, T0 + timedelta(seconds=i))
    assert estado.fallidos == 4
    assert not bloqueado(estado, T0 + timedelta(seconds=5))


def test_el_quinto_fallo_bloquea_15_minutos() -> None:
    estado = Intentos(0, None)
    for _ in range(5):
        estado = registrar_fallo(estado, T0)
    assert estado.bloqueado_hasta == T0 + timedelta(minutes=15)
    assert bloqueado(estado, T0 + timedelta(minutes=14, seconds=59))
    assert not bloqueado(estado, T0 + timedelta(minutes=15))


def test_pasado_el_bloqueo_se_empieza_de_cero() -> None:
    estado = Intentos(5, T0 + timedelta(minutes=15))
    despues = T0 + timedelta(minutes=16)
    estado = registrar_fallo(estado, despues)
    assert estado == Intentos(1, None)


def test_el_exito_borra_los_fallos() -> None:
    assert registrar_exito() == Intentos(0, None)


def test_sesion_vigente_a_las_11h59_y_vencida_a_las_12h() -> None:
    vence = T0 + DURACION_SESION
    assert sesion_vigente(vence, T0 + timedelta(hours=11, minutes=59))
    assert not sesion_vigente(vence, T0 + timedelta(hours=12))
