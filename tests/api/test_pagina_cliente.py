"""UX-03: textos y comportamiento de la página del cliente (/s/<token>). Sin base de datos.

La seguridad de TT-08 (misma página para cualquier token, cabeceras, 404 idéntico) se prueba
contra Postgres en test_seguimiento.py; acá solo el HTML que arma `pagina_cliente`.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from seguimiento.api.seguimiento import pagina_cliente
from seguimiento.dominio.seguimiento import TEXTO_CLIENTE, TEXTO_NO_DISPONIBLE

CON_NUMERO = pagina_cliente("011 15-5555-0000")  # número ficticio
SIN_NUMERO = pagina_cliente("")

hay_node = pytest.mark.skipif(shutil.which("node") is None, reason="falta Node")


def _script(html: str) -> str:
    return "\n".join(re.findall(r"<script>(.*?)</script>", html, flags=re.S))


def test_el_numero_se_normaliza_y_es_el_unico_dato_que_cambia() -> None:
    assert 'data-whatsapp="5491155550000"' in CON_NUMERO
    assert 'data-whatsapp=""' in SIN_NUMERO
    assert CON_NUMERO.replace("5491155550000", "") == SIN_NUMERO
    assert "__WHATSAPP__" not in CON_NUMERO


def test_un_numero_invalido_no_muestra_boton() -> None:
    assert pagina_cliente("123") == SIN_NUMERO
    assert pagina_cliente(None) == SIN_NUMERO
    assert pagina_cliente('"><script>') == SIN_NUMERO


def test_el_boton_abre_el_chat_con_un_mensaje_listo() -> None:
    assert "Escribinos por WhatsApp" in CON_NUMERO
    assert '"https://wa.me/" + WHATSAPP + "?text=" + encodeURIComponent(mensaje)' in CON_NUMERO
    assert "Hola, tengo una consulta sobre mi pedido" in CON_NUMERO
    assert 'rel="noopener noreferrer"' in CON_NUMERO


def test_sin_numero_dice_a_donde_escribir() -> None:
    assert "espondé el mensaje de WhatsApp donde te llegó este link." in SIN_NUMERO


@hay_node
def test_sin_numero_escribinos_pasa_a_responde_el_mensaje(tmp_path: Path) -> None:
    """Sin botón, cada texto de ayuda termina diciendo dónde escribir, con la mayúscula bien."""
    inicio = SIN_NUMERO.index("      var responder")
    fin = SIN_NUMERO.index("    }", inicio)
    calculo = SIN_NUMERO[inicio:fin]
    ayudas = [
        "Si tenés una consulta sobre tu pedido, escribinos.",
        "¿No lo recibiste? Escribinos.",
        "¿Tenés una consulta?",
    ]
    codigo = (
        f"var salida = {json.dumps(ayudas)}.map(function (ayuda) {{ var texto;\n"
        + calculo
        + "return texto; });\nconsole.log(JSON.stringify(salida));\n"
    )
    archivo = tmp_path / "sin_numero.js"
    archivo.write_text(codigo, encoding="utf-8")
    r = subprocess.run(["node", str(archivo)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [
        "Si tenés una consulta sobre tu pedido, respondé el mensaje de WhatsApp donde te llegó"
        " este link.",
        "¿No lo recibiste? Respondé el mensaje de WhatsApp donde te llegó este link.",
        "¿Tenés una consulta? Respondé el mensaje de WhatsApp donde te llegó este link.",
    ]


def test_link_vencido_tiene_un_solo_texto_y_dice_que_hacer() -> None:
    assert TEXTO_NO_DISPONIBLE == "Este link ya no está disponible."
    assert f'<h1 class="estado">{TEXTO_NO_DISPONIBLE}</h1>' in CON_NUMERO
    assert "Si tenés una consulta sobre tu pedido, escribinos." in CON_NUMERO


def test_los_titulos_de_estado_del_srs_no_cambian() -> None:
    """Los textos de §10.1 siguen llegando de la API; la página agrega abajo, no reemplaza."""
    assert TEXTO_CLIENTE[next(iter(TEXTO_CLIENTE))]  # existen
    assert "poner(estado, d.estado_texto)" in CON_NUMERO


def test_cada_estado_dice_que_esperar() -> None:
    for texto in (
        "Cuando salga, acá vas a ver el horario estimado.",
        "Asegurate de que haya alguien para recibirlo.",
        '"Lo entregamos a las "',
        "Va a ser por WhatsApp, para contarte cómo seguimos.",
        "¿No lo recibiste? Escribinos.",
        "Si querés adelantarte, escribinos.",
    ):
        assert texto in CON_NUMERO, texto


def test_en_preparacion_no_promete_un_segundo_mensaje() -> None:
    """RN-22: el aviso de preparación es el único mensaje; la página no dice "te avisamos"."""
    assert "Te avisamos por WhatsApp cuando salga" not in CON_NUMERO
    assert "function diaDeEntrega(fecha)" in CON_NUMERO
    assert '"miércoles", "jueves"' in CON_NUMERO


def test_franja_estimada_ultimo_movimiento_y_fecha_de_entrega() -> None:
    assert "<span>Horario estimado</span>" in CON_NUMERO
    assert "Llega " not in CON_NUMERO
    assert "Último movimiento: " in CON_NUMERO
    assert "Última actualización" not in CON_NUMERO
    assert "Esta página se actualiza sola, no hace falta recargarla." in CON_NUMERO
    assert "<dt>Fecha de entrega</dt>" in CON_NUMERO
    assert "<dt>Comprobante</dt>" in CON_NUMERO
    assert "Viene más demorado de lo previsto." in CON_NUMERO


def test_errores_de_carga_con_reintento_y_sin_conexion_con_hora() -> None:
    assert "Reintentar ahora" in CON_NUMERO
    assert "probamos de nuevo en un minuto" in CON_NUMERO
    assert "Sin conexión. Te mostramos lo último que vimos, a las " in CON_NUMERO


def test_pasos_tipo_seguimiento() -> None:
    for paso in ("Preparando", "En camino", "Entregado"):
        assert f">{paso}</li>" in CON_NUMERO
    assert 'aria-current", "step"' in CON_NUMERO


def test_vista_previa_de_whatsapp_sin_datos_del_pedido() -> None:
    previa = re.findall(r'<meta property="og:[a-z_]+" content="([^"]*)">', CON_NUMERO)
    assert previa == [
        "Seguimiento de tu pedido · Casa Gourmet",
        "Mirá en qué anda tu pedido.",
        "Casa Gourmet",
    ]
    assert '<meta name="robots" content="noindex, nofollow">' in CON_NUMERO


def test_accesibilidad_titulo_idioma_y_aviso_solo_del_estado() -> None:
    assert '<html lang="es-AR">' in CON_NUMERO
    assert '<div aria-live="polite"><h1 class="estado" id="estado"></h1></div>' in CON_NUMERO
    assert CON_NUMERO.count("aria-live") == 1
    assert ":focus-visible" in CON_NUMERO
    assert "border-left" not in CON_NUMERO


def test_no_menciona_pago_ni_datos_personales() -> None:
    for palabra in ("efectivo", "transferencia", "repartidor", "dirección", "teléfono"):
        assert palabra not in CON_NUMERO.lower(), palabra


@hay_node
def test_el_javascript_no_tiene_errores_de_sintaxis(tmp_path: Path) -> None:
    archivo = tmp_path / "cliente.js"
    archivo.write_text(_script(CON_NUMERO), encoding="utf-8")
    r = subprocess.run(["node", "--check", str(archivo)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@hay_node
def test_demorado_solo_si_paso_el_horario_y_sigue_abierto(tmp_path: Path) -> None:
    funcion = re.search(r"function demorado\(d, ahora\) \{.*?\n  \}", CON_NUMERO, flags=re.S)
    assert funcion
    hoy = {"dia": "20261202", "minutos": 13 * 60, "hora": "13:00"}
    casos = [
        ({"final": False, "fecha": "02/12/2026", "franja": "entre las 10:30 y las 12:30"}, True),
        ({"final": False, "fecha": "02/12/2026", "franja": "entre las 12:00 y las 14:00"}, False),
        ({"final": False, "fecha": "02/12/2026", "franja": "durante el día"}, False),
        ({"final": False, "fecha": "01/12/2026", "franja": "durante el día"}, True),
        ({"final": False, "fecha": "03/12/2026", "franja": "entre las 08:00 y las 10:00"}, False),
        ({"final": True, "fecha": "02/12/2026", "franja": None}, False),
    ]
    codigo = (
        funcion.group(0)
        + f"\nvar ahora = {json.dumps(hoy)};\n"
        + f"console.log(JSON.stringify({json.dumps([c for c, _ in casos])}"
        + ".map(function (d) { return demorado(d, ahora); })));\n"
    )
    archivo = tmp_path / "demorado.js"
    archivo.write_text(codigo, encoding="utf-8")
    r = subprocess.run(["node", str(archivo)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [esperado for _, esperado in casos]
