"""HU-03: textos y estados del tablero del día (funciones puras)."""

import pytest

from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago
from seguimiento.dominio.tablero import (
    EstadoAviso,
    estado_aviso,
    ordenes_faltantes,
    resumen_estados,
    texto_ordenes_faltantes,
    texto_pago,
)


def test_resumen_del_ejemplo_del_srs() -> None:
    conteo = {
        EstadoParada.ENTREGADA: 3,
        EstadoParada.LLEGANDO: 1,
        EstadoParada.EN_CAMINO: 22,
    }
    assert resumen_estados(conteo) == "3 entregadas, 1 llegando, 22 en camino"


def test_resumen_singular_y_sin_ceros() -> None:
    conteo = {
        EstadoParada.ENTREGADA: 1,
        EstadoParada.NO_ENTREGADA: 1,
        EstadoParada.PROGRAMADA: 1,
        EstadoParada.QUITADA: 2,
        EstadoParada.EN_CAMINO: 0,
    }
    assert resumen_estados(conteo) == ("1 entregada, 1 no entregada, 1 programada, 2 quitadas")


def test_resumen_sin_paradas() -> None:
    assert resumen_estados({}) == "Sin paradas"


@pytest.mark.parametrize(
    ("tiene_telefono", "activo", "enviado", "esperado"),
    [
        (False, False, False, EstadoAviso.SIN_TELEFONO),
        (False, True, False, EstadoAviso.SIN_TELEFONO),
        (False, True, True, EstadoAviso.SIN_TELEFONO),
        (True, True, False, EstadoAviso.PENDIENTE),
        (True, False, False, EstadoAviso.DESACTIVADO),
        (True, True, True, EstadoAviso.ENVIADO),
        (True, False, True, EstadoAviso.ENVIADO),
    ],
)
def test_estado_del_aviso(
    tiene_telefono: bool, activo: bool, enviado: bool, esperado: EstadoAviso
) -> None:
    resultado = estado_aviso(tiene_telefono=tiene_telefono, aviso_activo=activo, enviado=enviado)
    assert resultado is esperado


def test_texto_de_pago_y_cobro() -> None:
    assert texto_pago(FormaPago.EFECTIVO, Cobro.SI) == "Efectivo · cobrado"
    assert texto_pago(FormaPago.EFECTIVO, Cobro.NO) == "Efectivo · no cobrado"
    assert texto_pago(FormaPago.EFECTIVO, Cobro.SIN_DATO) == "Efectivo · cobro sin dato"
    assert texto_pago(FormaPago.TRANSFERENCIA, Cobro.NO_APLICA) == "Transferencia"
    assert texto_pago(FormaPago.ABONADO, Cobro.NO_APLICA) == "Abonado"
    assert texto_pago(FormaPago.SIN_DATO, Cobro.NO_APLICA) == "Sin dato"


def test_ordenes_faltantes() -> None:
    assert ordenes_faltantes([2, 3, 4]) == [1]  # el 1 era un trámite y no se cargó
    assert ordenes_faltantes([1, 2, 5, 7]) == [3, 4, 6]
    assert ordenes_faltantes([1, 2, 3]) == []
    assert ordenes_faltantes([0, 1, 2]) == []  # el 0 (viaje previo) no cuenta
    assert ordenes_faltantes([0, 2]) == [1]
    assert ordenes_faltantes([]) == []
    assert ordenes_faltantes([0]) == []


def test_texto_de_ordenes_faltantes() -> None:
    assert texto_ordenes_faltantes([]) is None
    assert texto_ordenes_faltantes([1]) == "Falta el orden 1 en la hoja: no es un pedido"
    assert texto_ordenes_faltantes([1, 4]) == "Faltan los órdenes 1 y 4 en la hoja: no son pedidos"
    assert texto_ordenes_faltantes([1, 4, 6]) == (
        "Faltan los órdenes 1, 4 y 6 en la hoja: no son pedidos"
    )


# --- Tipo de cliente en el tablero ---------------------------------------------------------


def test_insignia_y_texto_de_cada_tipo() -> None:
    from seguimiento.dominio.tablero import insignia_tipo, texto_tipo
    from seguimiento.dominio.tipo_cliente import TipoCliente

    assert [insignia_tipo(t) for t in TipoCliente] == ["P", "C", "M", "R"]
    assert insignia_tipo(None) == "?"
    assert texto_tipo(TipoCliente.MAYORISTA) == "Mayorista"
    assert texto_tipo(None) == "Sin clasificar"


def test_grupo_del_tablero_separa_las_sin_clasificar() -> None:
    from seguimiento.dominio.tablero import grupo_tablero
    from seguimiento.dominio.tipo_cliente import TipoCliente

    assert grupo_tablero(TipoCliente.PARTICULAR) == "AUTOMATICO"
    assert grupo_tablero(TipoCliente.CONSUMIDOR_FINAL) == "AUTOMATICO"
    assert grupo_tablero(TipoCliente.MAYORISTA) == "MANUAL"
    assert grupo_tablero(TipoCliente.REVENDEDOR) == "MANUAL"
    assert grupo_tablero(None) == "SIN_CLASIFICAR"


def test_texto_de_paradas_sin_clasificar() -> None:
    from seguimiento.dominio.tablero import sin_clasificar, texto_sin_clasificar
    from seguimiento.dominio.tipo_cliente import TipoCliente

    assert sin_clasificar([TipoCliente.PARTICULAR, None, None]) == 2
    assert texto_sin_clasificar(0) is None
    assert texto_sin_clasificar(1).startswith("1 parada sin clasificar")  # type: ignore[union-attr]
    assert texto_sin_clasificar(3).startswith("3 paradas sin clasificar")  # type: ignore[union-attr]
