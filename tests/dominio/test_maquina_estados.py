"""SRS §10.2: solo estas transiciones; cualquier otra se rechaza con error explícito."""

from itertools import product

import pytest

from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento
from seguimiento.dominio.maquina_estados import TransicionInvalida, validar_transicion

E = EstadoParada
O = OrigenEvento  # noqa: E741

# Copia literal de la tabla §10.2, una fila por (desde, hacia, quién).
VALIDAS: set[tuple[EstadoParada | None, EstadoParada, OrigenEvento]] = {
    (None, E.PROGRAMADA, O.IMPORTACION),
    (E.PROGRAMADA, E.EN_CAMINO, O.PANEL),
    (E.PROGRAMADA, E.EN_CAMINO, O.AUTOMATICO),
    (E.PROGRAMADA, E.EN_CAMINO, O.IMPORTACION),  # parada nueva en una ruta que ya salió (CU-03)
    (E.EN_CAMINO, E.LLEGANDO, O.AUTOMATICO),
    (E.EN_CAMINO, E.LLEGANDO, O.REPARTIDOR),  # "Voy a esta" (RN-12 bis)
    (E.LLEGANDO, E.EN_CAMINO, O.AUTOMATICO),
    *{
        (desde, hacia, quien)
        for desde in (E.EN_CAMINO, E.LLEGANDO)
        for hacia in (E.ENTREGADA, E.NO_ENTREGADA)
        for quien in (O.REPARTIDOR, O.PANEL)
    },
    *{
        (desde, E.EN_CAMINO, quien)
        for desde in (E.ENTREGADA, E.NO_ENTREGADA)
        for quien in (O.REPARTIDOR, O.PANEL)
    },
    *{(desde, E.QUITADA, O.IMPORTACION) for desde in (E.PROGRAMADA, E.EN_CAMINO, E.LLEGANDO)},
    (E.QUITADA, E.PROGRAMADA, O.IMPORTACION),
    (E.QUITADA, E.EN_CAMINO, O.IMPORTACION),
    (E.ENTREGADA, E.NO_ENTREGADA, O.PANEL),
    (E.NO_ENTREGADA, E.ENTREGADA, O.PANEL),
}

TODAS = list(product([None, *EstadoParada], EstadoParada, OrigenEvento))


def _motivo(hacia: EstadoParada) -> MotivoNoEntrega | None:
    return MotivoNoEntrega.NO_HABIA_NADIE if hacia is E.NO_ENTREGADA else None


@pytest.mark.parametrize(("desde", "hacia", "origen"), sorted(VALIDAS, key=str))
def test_transicion_valida_se_acepta(desde, hacia, origen) -> None:
    validar_transicion(desde, hacia, origen, _motivo(hacia))


@pytest.mark.parametrize(
    ("desde", "hacia", "origen"), [t for t in TODAS if t not in VALIDAS], ids=str
)
def test_cualquier_otra_transicion_se_rechaza_con_error_explicito(desde, hacia, origen) -> None:
    with pytest.raises(TransicionInvalida) as error:
        validar_transicion(desde, hacia, origen, _motivo(hacia))
    mensaje = str(error.value)
    assert hacia.value in mensaje
    assert origen.value in mensaje
    assert (desde.value if desde else "alta") in mensaje


def test_la_tabla_cubre_todas_las_combinaciones_sin_ambiguedad() -> None:
    assert len(TODAS) == 7 * 6 * 4
    assert len(VALIDAS) == 1 + 3 + 3 + 8 + 4 + 3 + 2 + 2


def test_no_entregada_exige_motivo() -> None:
    with pytest.raises(TransicionInvalida, match="motivo"):
        validar_transicion(E.EN_CAMINO, E.NO_ENTREGADA, O.REPARTIDOR, None)


def test_la_correccion_entregada_a_no_entregada_exige_motivo() -> None:
    with pytest.raises(TransicionInvalida, match="motivo"):
        validar_transicion(E.ENTREGADA, E.NO_ENTREGADA, O.PANEL, None)


def test_el_motivo_solo_va_con_no_entregada() -> None:
    with pytest.raises(TransicionInvalida, match="motivo"):
        validar_transicion(E.EN_CAMINO, E.ENTREGADA, O.REPARTIDOR, MotivoNoEntrega.RECHAZO)
