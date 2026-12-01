"""HU-17: reglas puras del resumen y la edición de cobros (RF-32, RF-33, RN-13)."""

import pytest

from seguimiento.dominio.cobros import (
    CobroNoEditable,
    TotalesCobro,
    texto_edicion,
    totales,
    validar_edicion,
)
from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago

E = EstadoParada


def test_tres_entregas_con_si_no_y_sin_dato_dan_1_1_1() -> None:
    resultado = totales(
        [(E.ENTREGADA, Cobro.SI), (E.ENTREGADA, Cobro.NO), (E.ENTREGADA, Cobro.SIN_DATO)]
    )
    assert resultado == TotalesCobro(si=1, no=1, sin_dato=1, sin_entregar=0)
    assert resultado.entregadas == 3


def test_sin_paradas_todo_en_cero() -> None:
    assert totales([]) == TotalesCobro()


def test_solo_las_entregadas_cuentan_en_sí_no_y_sin_dato() -> None:
    resultado = totales(
        [
            (E.ENTREGADA, Cobro.SI),
            (E.EN_CAMINO, Cobro.SIN_DATO),
            (E.LLEGANDO, Cobro.SIN_DATO),
            (E.NO_ENTREGADA, Cobro.SI),  # un cobro viejo no cuenta si no se entregó
            (E.PROGRAMADA, Cobro.SIN_DATO),
        ]
    )
    assert resultado == TotalesCobro(si=1, no=0, sin_dato=0, sin_entregar=4)


@pytest.mark.parametrize("nuevo", [Cobro.SI, Cobro.NO, Cobro.SIN_DATO])
def test_una_entrega_en_efectivo_se_puede_editar(nuevo: Cobro) -> None:
    validar_edicion(FormaPago.EFECTIVO, E.ENTREGADA, nuevo)


@pytest.mark.parametrize("forma", [FormaPago.TRANSFERENCIA, FormaPago.ABONADO, FormaPago.SIN_DATO])
def test_fuera_del_efectivo_no_hay_cobro_que_editar(forma: FormaPago) -> None:
    with pytest.raises(CobroNoEditable, match="efectivo"):
        validar_edicion(forma, E.ENTREGADA, Cobro.SI)


@pytest.mark.parametrize(
    "estado", [E.PROGRAMADA, E.EN_CAMINO, E.LLEGANDO, E.NO_ENTREGADA, E.QUITADA]
)
def test_una_parada_sin_entregar_no_se_edita(estado: EstadoParada) -> None:
    with pytest.raises(CobroNoEditable, match="entregada"):
        validar_edicion(FormaPago.EFECTIVO, estado, Cobro.SI)


def test_no_aplica_no_es_un_valor_editable() -> None:
    with pytest.raises(CobroNoEditable, match="Sí, No o Sin dato"):
        validar_edicion(FormaPago.EFECTIVO, E.ENTREGADA, Cobro.NO_APLICA)


def test_el_historial_dice_de_que_a_que_se_cambio() -> None:
    assert texto_edicion("SIN_DATO", "SI") == "Cobro editado: Sin dato → Sí"
    assert texto_edicion("SI", "NO") == "Cobro editado: Sí → No"
    assert texto_edicion("raro", "NO") == "Cobro editado: raro → No"
