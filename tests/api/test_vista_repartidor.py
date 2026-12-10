"""HU-08: lo que el celular del repartidor ve de su ruta, contra Postgres real."""

import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from datetime import UTC, date, datetime, time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from seguimiento.api.limite import limitador_publico
from seguimiento.api.main import app
from seguimiento.api.paradas import ahora
from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Parada, Pedido, Ruta
from seguimiento.infra.servicio_links import crear_link_repartidor

pytestmark = pytest.mark.integracion

MEDIODIA = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)  # 12:00 ART del día de la ruta


@pytest.fixture
def cliente(engine: Engine) -> Iterator[TestClient]:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    limitador_publico.reiniciar()
    app.dependency_overrides[get_session] = sesion
    app.dependency_overrides[ahora] = lambda: MEDIODIA
    yield TestClient(app)
    app.dependency_overrides.clear()


def _parada(s: Session, ruta: Ruta, orden: int, **campos: object) -> Parada:
    pedido = Pedido(
        comprobante=f"FA9999-{ruta.id:03d}{orden:04d}",
        nombre=campos.pop("cliente", f"Cliente Ficticio {orden}"),
        telefono=campos.pop("telefono", None),
    )
    s.add(pedido)
    s.flush()
    parada = Parada(ruta_id=ruta.id, pedido_id=pedido.id, orden=orden, **campos)
    s.add(parada)
    return parada


@pytest.fixture
def token(engine: Engine) -> str:
    """Ruta ficticia: viaje previo (orden 0), una en efectivo, una llegando, una quitada."""
    with Session(engine) as s:
        ruta = Ruta(fecha=date(2026, 11, 24), repartidor="Repartidor Uno")
        s.add(ruta)
        s.flush()
        # A propósito fuera de orden: la API ordena por `orden`.
        _parada(
            s, ruta, 3, direccion="Calle Tres 3", localidad="Pilar", estado=EstadoParada.EN_CAMINO,
            hora_aprox=time(11, 30), forma_pago=FormaPago.EFECTIVO, cobro=Cobro.NO_APLICA,
            comentario="Dejar con el portero\nllamar antes", telefono="11 5555-0003",
        )  # fmt: skip
        _parada(
            s, ruta, 1, direccion="Calle Uno 1", localidad="Olivos",
            estado=EstadoParada.ENTREGADA, hora_aprox=time(9, 30),
            forma_pago=FormaPago.EFECTIVO, cobro=Cobro.SI,
        )  # fmt: skip
        _parada(
            s, ruta, 2, direccion="Calle Dos 2", localidad="Béccar",
            estado=EstadoParada.LLEGANDO, hora_aprox=time(10, 15),
            forma_pago=FormaPago.TRANSFERENCIA, telefono="11 5555-0002",
        )  # fmt: skip
        _parada(s, ruta, 4, direccion="Calle Cuatro 4", estado=EstadoParada.QUITADA)
        _parada(s, ruta, 0, direccion="Depósito", estado=EstadoParada.ENTREGADA)
        s.flush()
        link = crear_link_repartidor(s, ruta.id, MEDIODIA).link
        s.commit()
        return link.token


def test_las_paradas_vienen_en_orden_y_sin_las_quitadas(cliente: TestClient, token: str) -> None:
    r = cliente.get(f"/api/repartidor/{token}/paradas")
    assert r.status_code == 200
    assert [p["orden"] for p in r.json()["paradas"]] == [0, 1, 2, 3]


def test_cada_parada_trae_lo_que_el_repartidor_necesita(cliente: TestClient, token: str) -> None:
    paradas = cliente.get(f"/api/repartidor/{token}/paradas").json()["paradas"]
    tres = paradas[3]
    assert tres["hora"] == "11:30"
    assert tres["cliente"] == "Cliente Ficticio 3"
    assert tres["direccion"] == "Calle Tres 3"
    assert tres["localidad"] == "Pilar"
    assert tres["telefono"] == "11 5555-0003"
    assert tres["telefono_url"] == "tel:+541155550003"
    assert tres["comentario"] == "Dejar con el portero\nllamar antes"  # completo, tal cual
    assert tres["maps_url"].startswith("https://www.google.com/maps/dir/?api=1&destination=")
    assert "Calle%20Tres%203%2C%20Pilar%2C%20Buenos%20Aires%2C%20Argentina" in tres["maps_url"]
    assert tres["maps_destino"] == "Calle Tres 3, Pilar, Buenos Aires, Argentina"
    assert tres["estado"] == "EN_CAMINO"
    assert tres["estado_texto"] == "En camino"


def test_cobrar_efectivo_solo_en_las_abiertas_de_efectivo(cliente: TestClient, token: str) -> None:
    paradas = {
        p["orden"]: p for p in cliente.get(f"/api/repartidor/{token}/paradas").json()["paradas"]
    }
    assert paradas[3]["cobrar_efectivo"] is True
    assert paradas[2]["cobrar_efectivo"] is False  # transferencia
    assert paradas[1]["cobrar_efectivo"] is False  # efectivo, pero ya entregada
    assert paradas[1]["cobro"] == "SI"


def test_la_llegando_viene_marcada(cliente: TestClient, token: str) -> None:
    datos = cliente.get(f"/api/repartidor/{token}/paradas").json()
    llegando = next(p for p in datos["paradas"] if p["estado"] == "LLEGANDO")
    assert datos["llegando_id"] == llegando["id"]


def test_sin_llegando_no_hay_marca(cliente: TestClient, engine: Engine, token: str) -> None:
    with Session(engine) as s:
        for p in s.query(Parada).filter(Parada.estado == EstadoParada.LLEGANDO):
            p.estado = EstadoParada.EN_CAMINO
        s.commit()
    assert cliente.get(f"/api/repartidor/{token}/paradas").json()["llegando_id"] is None


def test_datos_faltantes_no_rompen_la_vista(cliente: TestClient, token: str) -> None:
    primera = cliente.get(f"/api/repartidor/{token}/paradas").json()["paradas"][0]
    assert primera["telefono"] is None
    assert primera["telefono_url"] is None
    assert primera["comentario"] is None
    assert primera["hora"] is None
    assert primera["localidad"] is None


def test_encabezado_con_la_ruta_y_el_repartidor(cliente: TestClient, token: str) -> None:
    ruta = cliente.get(f"/api/repartidor/{token}/paradas").json()["ruta"]
    assert ruta == {"fecha": "2026-11-24", "repartidor": "Repartidor Uno"}


def test_no_se_cachea_y_no_se_filtra_el_pedido(cliente: TestClient, token: str) -> None:
    r = cliente.get(f"/api/repartidor/{token}/paradas")
    assert r.headers["cache-control"] == "no-store"
    assert "FA9999" not in r.text  # el comprobante no es asunto del repartidor


def test_un_link_invalido_responde_igual_que_en_ruta(cliente: TestClient) -> None:
    falso = "z" * 22
    r = cliente.get(f"/api/repartidor/{falso}/paradas")
    assert r.status_code == 404
    assert r.json() == cliente.get(f"/api/repartidor/{falso}/ruta").json()


def test_link_vencido_ya_no_muestra_nada(cliente: TestClient, token: str) -> None:
    app.dependency_overrides[ahora] = lambda: datetime(2026, 11, 25, 3, 0, 0, tzinfo=UTC)
    assert cliente.get(f"/api/repartidor/{token}/paradas").status_code == 404


def test_la_pantalla_abre_sin_sesion_y_no_lleva_el_token(cliente: TestClient, token: str) -> None:
    r = cliente.get(f"/r/{token}")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "noindex" in r.headers["x-robots-tag"]
    assert token not in r.text  # el token se lee de la dirección, no del HTML


def test_la_pantalla_es_igual_con_cualquier_token(cliente: TestClient, token: str) -> None:
    assert cliente.get(f"/r/{token}").text == cliente.get("/r/" + "z" * 22).text


def test_la_pantalla_cumple_lo_pedido_para_el_celular(cliente: TestClient, token: str) -> None:
    html = cliente.get(f"/r/{token}").text
    assert 'name="viewport"' in html and "width=device-width" in html
    assert 'lang="es"' in html
    assert "COBRAR EFECTIVO" in html
    assert "min-height:48px" in html.replace(" ", "")
    assert "scrollIntoView" in html
    assert "Cómo llegar" in html
    # El botón se llama "No entregado", no "No pude".
    assert "No pude" not in html


def test_la_pantalla_ofrece_deshacer_el_ultimo_toque_durante_2_minutos(
    cliente: TestClient, token: str
) -> None:
    """HU-11: la barra "Deshacer" dura 2 minutos y usa el endpoint de deshacer."""
    html = cliente.get(f"/r/{token}").text
    assert 'id="deshacer-boton"' in html and ">Deshacer<" in html
    assert "2 * 60 * 1000" in html  # el plazo que ve el repartidor
    assert '"/deshacer"' in html and "deshace:" in html  # nombra el toque que deshace
    assert "cola.splice" in html  # si todavía no salió del celular, se borra de la cola


def test_la_pantalla_registra_la_entrega_al_instante_y_pregunta_el_cobro(
    cliente: TestClient, token: str
) -> None:
    html = cliente.get(f"/r/{token}").text
    assert '"Entregado"' in html
    assert ">¿Cobraste el efectivo?<" in html
    # Obligatoria: "Volver" no marca nada. El "No" dice que igual se entregó.
    for boton in (">Sí, cobré el efectivo<", ">No cobré, pero lo entregué<", ">Volver sin marcar"):
        assert boton in html
    assert "id_accion" in html and "randomUUID" in html  # clave de la acción, del celular
    assert "ocurrido_en" in html  # hora del celular (RN-20)
    assert "min-height:56px" in html.replace(" ", "")  # botón grande, fácil de tocar


def test_la_pantalla_pide_el_motivo_de_la_no_entrega(cliente: TestClient, token: str) -> None:
    html = cliente.get(f"/r/{token}").text
    assert '"No entregado"' in html  # el botón de la parada, junto a "Entregado"
    for motivo in (
        "No responde",
        "Dirección incorrecta o no encontrada",
        "Rechazó el pedido",
        "Otro",
    ):
        assert f"{motivo}</label>" in html
    for valor in ("NO_HABIA_NADIE", "DIRECCION_INCORRECTA", "RECHAZO", "OTRO"):
        assert f'value="{valor}"' in html
    assert 'id="motivo-confirmar"' in html and "disabled" in html  # sin motivo no se confirma
    assert ">Volver sin marcar nada<" in html  # Volver no marca nada
    assert "NO_ENTREGADA" in html and "No entregada" in html  # se ve al instante (RNF-07)


def test_el_service_worker_sirve_bajo_r_y_no_se_guarda_en_cache(
    cliente: TestClient, token: str
) -> None:
    """HU-12: /r/sw.js (alcance solo /r/) y la cáscara que guarda para abrir sin señal."""
    r = cliente.get("/r/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["cache-control"] == "no-cache"  # el navegador revisa si hay uno nuevo
    assert "__VERSION__" not in r.text
    assert token not in r.text and "/api/" not in r.text  # no toca la API ni lleva datos
    assert '"/r/shell"' in r.text and '"navigate"' in r.text

    cascara = cliente.get("/r/shell")
    assert cascara.status_code == 200
    assert cascara.text == cliente.get(f"/r/{token}").text  # es la misma pantalla
    assert cascara.headers["cache-control"] == "no-store"


def test_el_service_worker_cambia_de_version_con_la_pantalla() -> None:
    from seguimiento.api import vista_repartidor as v

    assert v.VERSION_PAGINA in v.SERVICE_WORKER
    otra = v.hashlib.sha256((v.PAGINA + "x" + v.SERVICE_WORKER).encode()).hexdigest()[:12]
    assert otra != v.VERSION_PAGINA


def test_la_pantalla_guarda_lo_pendiente_en_el_celular_y_reenvia(
    cliente: TestClient, token: str
) -> None:
    """HU-12: cola persistente, estado de conexión y reenvío automático."""
    html = cliente.get(f"/r/{token}").text
    assert "indexedDB" in html and '"/r/sw.js"' in html
    assert 'id="estado"' in html and "pendientes" in html and "de enviar" in html
    assert "Enviar ahora" in html  # reintento manual además del automático
    assert "30 * 1000" in html and '"online"' in html and "visibilitychange" in html
    assert "AbortController" in html  # una señal colgada no frena la cola para siempre
    assert "No pude" not in html


# --- UX-02: claridad de la pantalla del repartidor (solo presentación y textos) -----------------


def test_entregado_y_no_entregado_no_se_confunden(cliente: TestClient, token: str) -> None:
    """Uno arriba del otro, separados, y distintos por forma (relleno / borde), no solo color."""
    html = cliente.get(f"/r/{token}").text
    css = html.replace(" ", "")
    assert ".acciones button.noentregar{margin-top:16px}".replace(" ", "") in css
    assert "button.grande.peligro{background:#fff;color:var(--rojo);border:3px" in css
    assert '"grande peligro noentregar"' in html and '"grande entregar"' in html
    assert 'aria-label", "Entregado: "' in html and 'aria-label", "No entregado: "' in html
    assert ".acciones{display:flex" not in css  # ya no van lado a lado


def test_deshacer_dice_que_ya_quedo_marcado_y_no_tapa_el_pulgar(
    cliente: TestClient, token: str
) -> None:
    html = cliente.get(f"/r/{token}").text
    assert '"Marcaste " + nombre(p) + " como "' in html
    assert '"Deshacer " + mmss' in html
    # Botón con borde a la derecha, no un botón blanco a todo el ancho.
    assert "#deshacer-boton{flex:none" in html.replace(" ", "")


def test_conexion_y_avisos_se_ven_distintos(cliente: TestClient, token: str) -> None:
    html = cliente.get(f"/r/{token}").text
    css = html.replace(" ", "")
    assert "#estado{position:sticky;top:0" in css and "background:#333" in css
    assert (
        "#aviso{margin:0012px;padding:12px;border-radius:10px;background:var(--ambar-fondo)" in css
    )
    assert "Guardado en el celular, falta enviar" in html
    assert "Sin señal · " in html


def test_los_textos_hablan_de_administracion_y_dicen_que_hacer(
    cliente: TestClient, token: str
) -> None:
    html = cliente.get(f"/r/{token}").text
    assert "oficina" not in html.lower()
    assert "Avisale a Administración que cobraste el efectivo." in html
    assert "Pedile uno nuevo a Administración." in html
    assert "Tu ruta todavía no tiene paradas. Si te parece un error, " in html
    assert 'id="reintentar"' in html and ">Reintentar<" in html
    assert "error.detail" not in html  # el texto del servidor no se muestra tal cual


def test_progreso_proxima_y_ruta_terminada(cliente: TestClient, token: str) -> None:
    html = cliente.get(f"/r/{token}").text
    assert 'id="progreso"' in html and '"Hechas " + hechas.length + " de " + total' in html
    assert 'id="ir-proxima"' in html and '"Ir a la próxima: "' in html
    assert 'id="fin"' in html and '"Ruta terminada"' in html
    assert '"Estás llegando"' in html


def test_las_cerradas_se_compactan_y_se_despliegan(cliente: TestClient, token: str) -> None:
    html = cliente.get(f"/r/{token}").text
    assert '"Ver datos"' in html and '"Ocultar datos"' in html and "aria-expanded" in html


def test_el_motivo_explica_por_que_no_se_puede_confirmar(cliente: TestClient, token: str) -> None:
    html = cliente.get(f"/r/{token}").text
    assert 'aria-describedby="motivo-falta"' in html
    assert "Elegí un motivo para confirmar." in html
    assert "Escribí qué pasó para confirmar." in html


def test_atras_cierra_los_dialogos_sin_cambiar_la_direccion(
    cliente: TestClient, token: str
) -> None:
    html = cliente.get(f"/r/{token}").text
    assert 'history.pushState({dialogo: true}, "")' in html  # sin dirección: el token no cambia
    assert '"popstate"' in html


def test_letra_grande_foco_visible_y_sin_emojis(cliente: TestClient, token: str) -> None:
    html = cliente.get(f"/r/{token}").text
    css = html.replace(" ", "")
    assert "font:18px/1.4system-ui" in css
    assert ":focus-visible{outline:3pxsolidvar(--azul)" in css
    assert "✓" not in html and "✕" not in html and "⏳" not in html  # íconos dibujados en SVG


@pytest.mark.skipif(shutil.which("node") is None, reason="falta Node para revisar el JavaScript")
def test_el_javascript_de_la_pantalla_no_tiene_errores_de_sintaxis(
    cliente: TestClient, token: str, tmp_path: Path
) -> None:
    """El script va dentro de un texto de Python: una comilla o una barra mal puesta lo rompe."""
    html = cliente.get(f"/r/{token}").text
    for numero, codigo in enumerate(re.findall(r"<script>(.*?)</script>", html, flags=re.S)):
        archivo = tmp_path / f"repartidor{numero}.js"
        archivo.write_text(codigo, encoding="utf-8")
        resultado = subprocess.run(
            ["node", "--check", str(archivo)], capture_output=True, text=True, check=False
        )
        assert resultado.returncode == 0, resultado.stderr


def test_la_pantalla_ofrece_abrir_las_proximas_paradas_en_maps(
    cliente: TestClient, token: str
) -> None:
    html = cliente.get(f"/r/{token}").text
    assert 'id="maps-tramo"' in html and '"Abrir en Maps las próximas "' in html
    assert "var MAX_PARADAS_MAPS = 10;" in html and "var MAX_LARGO_URL_MAPS = 2048;" in html
    assert "__MAX_" not in html
    assert '"Sin dirección, no van en Maps: "' in html
    assert '"Cuando las termines, tocalo de nuevo y carga las siguientes."' in html


def _parada_js(orden: int, **campos: object) -> dict[str, object]:
    p: dict[str, object] = {
        "id": orden, "orden": orden, "cliente": f"Cliente Ficticio {orden}",
        "estado": "EN_CAMINO", "puede_entregar": True,
        "maps_destino": f"Calle Inventada {orden}, Localidad Ficticia, Buenos Aires, Argentina",
    }  # fmt: skip
    p.update(campos)
    return p


def _tramo(html: str, paradas: list[dict[str, object]], tmp_path: Path) -> dict[str, object]:
    """Corre en Node la parte de la pantalla que elige las paradas del tramo."""
    inicio = html.index("  // inicio-tramo-maps")
    fin = html.index("  // fin-tramo-maps")
    codigo = (
        html[inicio:fin]
        + f"var t = tramoMaps({json.dumps(paradas)});\n"
        + "console.log(JSON.stringify({ordenes: t.paradas.map(function (p) { return p.orden; }),"
        + " url: t.url, sin: t.sinDireccion.map(function (p) { return p.orden; }),"
        + " quedan: t.quedan}));\n"
    )
    archivo = tmp_path / "tramo.js"
    archivo.write_text(codigo, encoding="utf-8")
    r = subprocess.run(["node", str(archivo)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


hay_node = pytest.mark.skipif(shutil.which("node") is None, reason="falta Node")


@hay_node
def test_el_tramo_lleva_10_abiertas_en_orden_y_despues_las_siguientes(
    cliente: TestClient, token: str, tmp_path: Path
) -> None:
    html = cliente.get(f"/r/{token}").text
    paradas = [_parada_js(0, estado="ENTREGADA", puede_entregar=False)]
    paradas += [_parada_js(n) for n in range(1, 26)]
    t = _tramo(html, paradas, tmp_path)
    assert t["ordenes"] == list(range(1, 11))
    assert t["quedan"] == 15
    consulta = parse_qs(urlsplit(t["url"]).query)
    assert t["url"].startswith("https://www.google.com/maps/dir/?api=1&destination=")
    assert "origin" not in consulta  # sale desde donde está el celular
    assert consulta["destination"] == [paradas[10]["maps_destino"]]
    assert consulta["waypoints"][0].split("|") == [p["maps_destino"] for p in paradas[1:10]]
    # Entregadas las primeras 10, el mismo botón arma las 10 siguientes.
    for p in paradas[1:11]:
        p.update(estado="ENTREGADA", puede_entregar=False)
    assert _tramo(html, paradas, tmp_path)["ordenes"] == list(range(11, 21))


@hay_node
def test_el_tramo_pone_primero_la_llegando_y_saltea_las_sin_direccion(
    cliente: TestClient, token: str, tmp_path: Path
) -> None:
    html = cliente.get(f"/r/{token}").text
    paradas = [_parada_js(n) for n in range(1, 13)]
    paradas[6]["estado"] = "LLEGANDO"  # "Voy a esta" en la 7
    paradas[2]["maps_destino"] = None  # la 3 no tiene dirección
    paradas[4].update(estado="NO_ENTREGADA", puede_entregar=False)
    t = _tramo(html, paradas, tmp_path)
    assert t["ordenes"] == [7, 1, 2, 4, 6, 8, 9, 10, 11, 12]
    assert t["sin"] == [3]
    assert t["quedan"] == 0
    # Con una sola abierta, la URL no lleva paradas intermedias.
    sola = _tramo(html, [_parada_js(1)], tmp_path)
    assert "waypoints" not in sola["url"]


@hay_node
def test_el_tramo_recorta_si_la_direccion_de_maps_queda_demasiado_larga(
    cliente: TestClient, token: str, tmp_path: Path
) -> None:
    html = cliente.get(f"/r/{token}").text
    largo = "Calle Inventada Con Un Nombre Muy Largo Para La Prueba " * 4
    paradas = [_parada_js(n, maps_destino=f"{largo}{n}, Buenos Aires") for n in range(1, 11)]
    t = _tramo(html, paradas, tmp_path)
    assert len(t["url"]) <= 2048
    assert 2 <= len(t["ordenes"]) < 10
    assert t["quedan"] == 10 - len(t["ordenes"])
