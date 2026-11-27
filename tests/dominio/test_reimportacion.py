"""CU-03 / RF-08: comparar la ruta guardada con la hoja nueva. Datos ficticios."""

from datetime import time

from seguimiento.dominio.entidades import EstadoParada, FormaPago
from seguimiento.dominio.hoja_ruta import ParadaLeida
from seguimiento.dominio.reimportacion import (
    ParadaGuardada,
    comparar,
    ordenes_finales,
)

E = EstadoParada


def guardada(
    id_: int, orden: int, estado: EstadoParada = E.EN_CAMINO, **cambios: object
) -> ParadaGuardada:
    datos: dict[str, object] = {
        "parada_id": id_,
        "comprobante": f"FA0001-{id_:08d}",
        "orden": orden,
        "estado": estado,
        "cliente": f"Cliente {id_}",
        "hora": time(10, 0),
        "direccion": f"Calle Ficticia {id_}",
        "localidad": "Martínez",
        "telefono": "1100000001",
        "comentario": "sin novedades",
        "forma_pago": FormaPago.ABONADO,
    }
    datos.update(cambios)
    return ParadaGuardada(**datos)  # type: ignore[arg-type]


def hoja(id_: int, orden: int, **cambios: object) -> ParadaLeida:
    datos: dict[str, object] = {
        "fila": orden + 5,
        "orden": orden,
        "hora": time(10, 0),
        "cliente": f"Cliente {id_}",
        "direccion": f"Calle Ficticia {id_}",
        "localidad": "Martínez",
        "telefono": "1100000001",
        "comprobante": f"FA0001-{id_:08d}",
        "forma_pago": FormaPago.ABONADO,
        "reprogramado": False,
        "comentario": "sin novedades",
    }
    datos.update(cambios)
    return ParadaLeida(**datos)  # type: ignore[arg-type]


def test_la_misma_hoja_no_cambia_nada() -> None:
    plan = comparar([guardada(1, 1), guardada(2, 2)], [hoja(1, 1), hoja(2, 2)])
    assert not plan.hay_cambios
    assert len(plan.sin_cambios) == 2


def test_parada_agregada_es_nueva() -> None:
    plan = comparar([guardada(1, 1)], [hoja(1, 1), hoja(2, 2)])
    assert [p.comprobante for p in plan.nuevas] == ["FA0001-00000002"]
    assert plan.hay_cambios


def test_parada_que_ya_no_esta_se_quita_si_sigue_abierta() -> None:
    for estado in (E.PROGRAMADA, E.EN_CAMINO, E.LLEGANDO):
        plan = comparar([guardada(1, 1, estado), guardada(2, 2)], [hoja(2, 2)])
        assert [g.parada_id for g in plan.quitadas] == [1]
        assert plan.cerradas_ausentes == ()


def test_entregada_o_no_entregada_que_ya_no_esta_se_mantiene_con_advertencia() -> None:
    cerradas = [guardada(1, 1, E.ENTREGADA), guardada(2, 2, E.NO_ENTREGADA)]
    plan = comparar([*cerradas, guardada(3, 3)], [hoja(3, 3)])
    assert [g.parada_id for g in plan.cerradas_ausentes] == [1, 2]
    assert plan.quitadas == ()


def test_quitada_que_sigue_ausente_no_cuenta_como_cambio() -> None:
    plan = comparar([guardada(1, 1, E.QUITADA), guardada(2, 2)], [hoja(2, 2)])
    assert not plan.hay_cambios
    assert len(plan.sin_cambios) == 2


def test_quitada_que_vuelve_a_la_hoja_reaparece() -> None:
    plan = comparar([guardada(1, 1, E.QUITADA)], [hoja(1, 4)])
    assert [(g.parada_id, h.orden) for g, h in plan.reaparecen] == [(1, 4)]
    assert plan.nuevas == ()


def test_informa_que_campos_cambiaron() -> None:
    plan = comparar(
        [guardada(1, 1)],
        [
            hoja(
                1,
                3,
                hora=time(11, 30),
                direccion="Otra calle 5",
                telefono=None,
                comentario="portero eléctrico",
            )
        ],
    )
    (cambio,) = plan.con_cambios
    assert cambio.campos == ("orden", "hora", "direccion", "telefono", "comentario")


def test_vacio_y_none_son_lo_mismo() -> None:
    plan = comparar(
        [guardada(1, 1, comentario=None, direccion="")], [hoja(1, 1, comentario="", direccion="")]
    )
    assert not plan.hay_cambios


def test_una_entregada_que_sigue_en_la_hoja_puede_tener_cambios_de_datos() -> None:
    plan = comparar([guardada(1, 1, E.ENTREGADA)], [hoja(1, 1, localidad="Olivos")])
    (cambio,) = plan.con_cambios
    assert cambio.campos == ("localidad",)


def test_ya_salio_se_copia_al_plan() -> None:
    assert comparar([], [], ya_salio=True).ya_salio


# --- órdenes ---------------------------------------------------------------


def test_ordenes_cruzados_se_intercambian() -> None:
    finales = ordenes_finales([guardada(1, 1), guardada(2, 2)], [hoja(1, 2), hoja(2, 1)])
    assert finales == {1: 2, 2: 1}


def test_la_ausente_conserva_su_orden_si_nadie_lo_usa() -> None:
    assert ordenes_finales([guardada(1, 1), guardada(2, 2)], [hoja(1, 1)]) == {1: 1, 2: 2}


def test_la_ausente_cede_su_orden_a_una_nueva_y_va_al_final() -> None:
    # La parada 2 ya no está y la fila nueva (comprobante 9) toma el orden 2.
    finales = ordenes_finales([guardada(1, 1), guardada(2, 2)], [hoja(1, 1), hoja(9, 2)])
    assert finales == {1: 1, 2: 3}


def test_varias_ausentes_no_se_pisan_entre_si() -> None:
    guardadas = [guardada(1, 1), guardada(2, 2), guardada(3, 3)]
    finales = ordenes_finales(guardadas, [hoja(8, 1), hoja(9, 2), hoja(10, 3)])
    assert sorted(finales.values()) == [4, 5, 6]
