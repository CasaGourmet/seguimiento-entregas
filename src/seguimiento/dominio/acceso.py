"""Reglas de acceso al panel (SRS RF-02, RF-03, RF-04).

Puras: reciben la hora como dato y devuelven el estado nuevo. Guardarlo es cosa de la infra.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

INTENTOS_PERMITIDOS = 5  # RF-03
ESPERA_BLOQUEO = timedelta(minutes=15)  # RF-03
DURACION_SESION = timedelta(hours=12)  # RF-02
LARGO_MINIMO_CONTRASENA = 10  # RF-04


class ContrasenaInvalida(ValueError):
    """La contraseña no cumple el mínimo (RF-04)."""


@dataclass(frozen=True)
class Intentos:
    fallidos: int
    bloqueado_hasta: datetime | None


def contrasena_valida(contrasena: str) -> None:
    if len(contrasena.strip()) < LARGO_MINIMO_CONTRASENA:
        raise ContrasenaInvalida(
            f"La contraseña necesita al menos {LARGO_MINIMO_CONTRASENA} caracteres"
        )


def bloqueado(estado: Intentos, ahora: datetime) -> bool:
    return estado.bloqueado_hasta is not None and ahora < estado.bloqueado_hasta


def registrar_fallo(estado: Intentos, ahora: datetime) -> Intentos:
    """Suma un fallo. Si el bloqueo anterior ya terminó, se cuenta desde cero."""
    if estado.bloqueado_hasta is not None and ahora >= estado.bloqueado_hasta:
        estado = Intentos(0, None)
    fallidos = estado.fallidos + 1
    if fallidos >= INTENTOS_PERMITIDOS:
        return Intentos(fallidos, ahora + ESPERA_BLOQUEO)
    return Intentos(fallidos, None)


def registrar_exito() -> Intentos:
    return Intentos(0, None)


def sesion_vigente(vence_en: datetime, ahora: datetime) -> bool:
    return ahora < vence_en
