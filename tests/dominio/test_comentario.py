"""RN-04/RN-05/RN-11: intérprete de la columna Comentario. Datos ficticios."""

import pytest

from seguimiento.dominio.comentario import (
    ComentarioInterpretado,
    ComentarioInvalido,
    FormaPago,
    detectar_forma_pago,
    es_reprogramado,
    extraer_comprobante,
    interpretar_comentario,
)

# (comentario, comprobante, forma de pago, reprogramado)
CASOS = [
    ("FB0010-00009001 efectivo", "FB0010-00009001", FormaPago.EFECTIVO, False),
    ("FB0010-00009002 abonado", "FB0010-00009002", FormaPago.ABONADO, False),
    ("FA0010-00009003 transfiere", "FA0010-00009003", FormaPago.TRANSFERENCIA, False),
    ("FB0010-00009004 transferencia hecha", "FB0010-00009004", FormaPago.TRANSFERENCIA, False),
    ("FB0010-00009005 reprogramado", "FB0010-00009005", FormaPago.SIN_DATO, True),
    ("FB0010-00009006", "FB0010-00009006", FormaPago.SIN_DATO, False),
    ("NOP0999-00009007 efectivo, antes de 12 hs", "NOP0999-00009007", FormaPago.EFECTIVO, False),
    ("FB0010-00009008 REPROGRAMADO efectivo", "FB0010-00009008", FormaPago.EFECTIVO, True),
    ("Tocar timbre 2B. FB0010-00009009 ABONADO", "FB0010-00009009", FormaPago.ABONADO, False),
    ("FB0010-00009010 efectivo y abonado", "FB0010-00009010", FormaPago.EFECTIVO, False),
    ("FB0010-00009011 transfiere o abonado", "FB0010-00009011", FormaPago.TRANSFERENCIA, False),
    (
        "FB0010-00009012 Efectivo - reprogramado del lunes",
        "FB0010-00009012",
        FormaPago.EFECTIVO,
        True,
    ),
]


@pytest.mark.parametrize(("texto", "comprobante", "pago", "repro"), CASOS)
def test_interpreta_comentarios(texto: str, comprobante: str, pago: FormaPago, repro: bool) -> None:
    assert interpretar_comentario(texto) == ComentarioInterpretado(
        comprobante=comprobante, forma_pago=pago, reprogramado=repro, texto=texto
    )


def test_el_texto_se_conserva_completo() -> None:
    texto = "  FB0010-00009001   efectivo  antes de 12 hs  "
    assert interpretar_comentario(texto).texto == texto


@pytest.mark.parametrize("texto", [None, "", "   ", "efectivo", "FB0010-9001", "fb0010-00009001"])
def test_sin_comprobante_es_error_de_fila(texto: str | None) -> None:
    with pytest.raises(ComentarioInvalido):
        interpretar_comentario(texto)


def test_usa_el_primer_comprobante() -> None:
    texto = "FB0010-00009001 reemplaza a FA0010-00009002"
    assert extraer_comprobante(texto) == "FB0010-00009001"


def test_extraer_comprobante_sin_match() -> None:
    assert extraer_comprobante("sin datos") is None


def test_comprobante_de_tres_letras() -> None:
    assert extraer_comprobante("NOP0999-00009001") == "NOP0999-00009001"


def test_restriccion_horaria_no_cambia_el_resultado() -> None:
    """RN-11: "antes de 12 hs" solo queda en el texto; no afecta nada más."""
    base = interpretar_comentario("FB0010-00009001 efectivo")
    con_restriccion = interpretar_comentario("FB0010-00009001 efectivo antes de 12 hs")
    assert con_restriccion.comprobante == base.comprobante
    assert con_restriccion.forma_pago == base.forma_pago
    assert con_restriccion.reprogramado == base.reprogramado
    assert "antes de 12 hs" in con_restriccion.texto


def test_forma_de_pago_prioridad() -> None:
    assert detectar_forma_pago("abonado, efectivo") == FormaPago.EFECTIVO
    assert detectar_forma_pago("abonado, transfiere") == FormaPago.TRANSFERENCIA
    assert detectar_forma_pago("nada") == FormaPago.SIN_DATO


def test_reprogramado_no_matchea_palabras_parecidas() -> None:
    assert es_reprogramado("Reprogramado") is True
    assert es_reprogramado("no reprogramadox") is False
