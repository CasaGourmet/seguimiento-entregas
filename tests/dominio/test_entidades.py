"""Vocabulario del modelo de dominio (SRS §10 y §16) y campos purgables (RN-18)."""

from seguimiento.dominio.entidades import (
    CAMPOS_PURGABLES,
    Cobro,
    EstadoParada,
    EstadoRuta,
    FormaPago,
    MotivoNoEntrega,
    OrigenEvento,
    ResolucionPedido,
    TipoLink,
    normalizar_repartidor,
)


def valores(enum_cls: type) -> set[str]:
    return {m.value for m in enum_cls}


def test_estados_de_parada_segun_srs_10_1() -> None:
    assert valores(EstadoParada) == {
        "PROGRAMADA",
        "EN_CAMINO",
        "LLEGANDO",
        "ENTREGADA",
        "NO_ENTREGADA",
        "QUITADA",
    }


def test_estados_de_ruta_segun_srs_10_1() -> None:
    assert valores(EstadoRuta) == {"PROGRAMADA", "EN_CAMINO", "CERRADA"}


def test_resolucion_del_pedido_segun_srs_10_1() -> None:
    assert valores(ResolucionPedido) == {"NINGUNA", "A_REPROGRAMAR", "DEVUELTO"}


def test_forma_de_pago_segun_rn_05() -> None:
    assert valores(FormaPago) == {"EFECTIVO", "TRANSFERENCIA", "ABONADO", "SIN_DATO"}


def test_cobro_segun_rn_13() -> None:
    assert valores(Cobro) == {"SI", "NO", "SIN_DATO", "NO_APLICA"}


def test_motivos_de_no_entrega_segun_d4() -> None:
    assert valores(MotivoNoEntrega) == {
        "NO_HABIA_NADIE",
        "DIRECCION_INCORRECTA",
        "RECHAZO",
        "OTRO",
    }


def test_quien_genera_un_evento_segun_10_2() -> None:
    assert valores(OrigenEvento) == {"IMPORTACION", "PANEL", "REPARTIDOR", "AUTOMATICO"}


def test_tipos_de_link_segun_rn_15() -> None:
    assert valores(TipoLink) == {"REPARTIDOR", "SEGUIMIENTO"}


def test_los_enums_se_comparan_como_texto() -> None:
    assert EstadoParada.ENTREGADA == "ENTREGADA"
    assert str(EstadoParada.ENTREGADA) == "ENTREGADA"


def test_campos_purgables_segun_rn_18_y_d6() -> None:
    assert {
        "pedido": frozenset({"nombre", "telefono"}),
        "parada": frozenset(
            {
                "direccion",
                "comentario",
                "nota_no_entrega",
                "kommo_lead_id",
                "kommo_identidad",
                "kommo_huella_verificada",
                "kommo_verificado_en",
            }
        ),
    } == CAMPOS_PURGABLES


def test_repartidor_normalizado_rn_07() -> None:
    assert normalizar_repartidor("  SÉRGIO   Pérez ") == "sergio perez"
    assert normalizar_repartidor("Sergio") == normalizar_repartidor(" sergio ")
