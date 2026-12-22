const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const root = resolve(__dirname, '../..');
const extension = (archivo) => readFileSync(resolve(root, 'extensions/whatsapp-logistica', archivo), 'utf8');
const tableroURL = 'https://disciplined-wisdom-production-38423fbb.up.railway.app/tablero';
const whatsapp = 'https://web.whatsapp.com/';
const aviso = `${whatsapp}send?phone=5491100000000&text=Aviso%20de%20prueba`;

function entornoExtension() {
  const pestanas = new Map([
    [5, { id: 5, windowId: 8, url: whatsapp, status: 'complete' }],
    [6, { id: 6, windowId: 8, url: whatsapp, status: 'complete' }],
  ]);
  const acciones = [];
  const estado = {};
  let editorLibre = true;
  let seleccionar;
  let recibir;
  const chrome = {
    action: {
      onClicked: { addListener: (fn) => { seleccionar = fn; } },
      setBadgeText: async () => {},
    },
    storage: { session: {
      get: async () => ({ ...estado }),
      set: async (datos) => { Object.assign(estado, datos); },
    } },
    runtime: { onMessage: { addListener: (fn) => { recibir = fn; } } },
    scripting: { executeScript: async () => [{ result: editorLibre }] },
    tabs: {
      get: async (id) => {
        if (!pestanas.has(id)) throw Error('Pestaña cerrada');
        return pestanas.get(id);
      },
      update: async (id, cambios) => {
        acciones.push(['actualizar', id, cambios.url]);
        const pestana = { ...pestanas.get(id), ...cambios };
        pestanas.set(id, pestana);
        return pestana;
      },
      create: async ({ windowId, url }) => {
        const pestana = { id: 10, windowId, url, status: 'complete' };
        acciones.push(['crear', pestana.id, url]);
        pestanas.set(pestana.id, pestana);
        return pestana;
      },
    },
    windows: { update: async () => {} },
  };
  vm.runInNewContext(extension('pestana.js'), { chrome, URL });
  const enviar = (accion, url, origen = tableroURL) => new Promise((resolve) => {
    const espera = recibir({ accion, url }, { url: origen, frameId: 0, tab: { windowId: 8 } }, resolve);
    if (!espera) resolve(undefined);
  });
  return {
    pestanas, acciones, enviar,
    seleccionar: (id) => seleccionar(pestanas.get(id)),
    ocupar: () => { editorLibre = false; },
  };
}

test('usa solo la pestaña elegida, incluso si hay otra de WhatsApp abierta', async () => {
  const e = entornoExtension();
  assert.equal(await e.enviar('consultar'), 'seleccionar');
  e.seleccionar(6);
  assert.equal(await e.enviar('consultar'), 'lista');
  assert.equal(await e.enviar('abrir', aviso), 'abierta');
  assert.equal(await e.enviar('abrir', aviso.replace('00000000', '00000001')), 'abierta');
  assert.deepEqual(e.acciones.map(([operacion, id]) => [operacion, id]), [
    ['actualizar', 6], ['actualizar', 6],
  ]);
});

test('reemplaza una pestaña cerrada una sola vez y reutiliza la nueva', async () => {
  const e = entornoExtension();
  e.seleccionar(5);
  await e.enviar('consultar');
  e.pestanas.delete(5);
  assert.equal(await e.enviar('abrir', aviso), 'abierta');
  assert.equal(await e.enviar('abrir', aviso), 'abierta');
  assert.deepEqual(e.acciones, [['crear', 10, aviso], ['actualizar', 10, aviso]]);
});

test('un borrador abierto, una navegación pendiente y una pestaña en otro sitio no se reemplazan', async () => {
  const e = entornoExtension();
  e.seleccionar(5);
  assert.equal(await e.enviar('consultar'), 'lista');
  e.ocupar();
  assert.equal(await e.enviar('abrir', aviso), 'ocupada');
  e.pestanas.get(5).pendingUrl = aviso;
  assert.equal(await e.enviar('consultar'), 'ocupada');
  e.pestanas.get(5).url = 'https://example.test/';
  assert.equal(await e.enviar('abrir', aviso), 'seleccionar');
  assert.deepEqual(e.acciones, []);
});

test('rechaza mensajes ajenos al tablero y enlaces ajenos al envío de WhatsApp', async () => {
  const e = entornoExtension();
  e.seleccionar(5);
  assert.equal(await e.enviar('abrir', aviso, 'https://example.test/tablero'), undefined);
  assert.equal(await e.enviar('abrir', aviso, tableroURL.replace('/tablero', '/importar')), undefined);
  for (const enlace of [aviso.replace('web.whatsapp.com', 'web.whatsapp.com.example.test'),
    aviso.replace('/send?', '/?'), `${aviso}&phone=5491100000001`, aviso.replace('549', '54')]) {
    assert.equal(await e.enviar('abrir', enlace), 'error');
  }
  assert.deepEqual(e.acciones, []);
});

function entornoTablero(respuestas) {
  const fuente = readFileSync(resolve(root, 'src/seguimiento/api/tablero.py'), 'utf8');
  const codigo = fuente.slice(fuente.indexOf('function solicitarWhatsApp('),
    fuente.indexOf('async function cambiarAviso('));
  const window = new EventTarget();
  const llamadas = [];
  const avisos = [];
  let recargas = 0;
  window.open = () => {
    llamadas.push('nueva');
    return { location: {} };
  };
  const chrome = { runtime: { id: 'prueba', sendMessage: async ({ accion }) => {
    llamadas.push(accion);
    return respuestas.shift();
  } } };
  const c = vm.createContext({
    window, Event, CustomEvent, crypto, setTimeout, clearTimeout, chrome,
    enCurso: new Set(), csrf: 'prueba', ultimosDatos: {},
    limpiarMensaje() {}, dibujar() {}, cargar() { recargas += 1; },
    boton: (texto, clase, fn) => ({ texto, pulsar: fn }),
    mostrarMensaje: (...args) => avisos.push(args),
    fetch: async () => {
      llamadas.push('post');
      return { ok: true, json: async () => ({ url_whatsapp: aviso }) };
    },
  });
  if (respuestas) vm.runInContext(extension('tablero.js'), c);
  vm.runInContext(codigo, c);
  const enviar = () => vm.runInContext('enviarAviso({id: 4, cliente: "Prueba"})', c);
  return { enviar, llamadas, avisos, recargas: () => recargas };
}

test('la integración evita la pestaña nueva y consulta antes de registrar el aviso', async () => {
  const e = entornoTablero(['lista', 'abierta']);
  await e.enviar();
  assert.deepEqual(e.llamadas, ['consultar', 'post', 'abrir']);
  assert.equal(e.avisos.at(-1)[0], 'ok');
});

test('con un borrador activo no se registra el aviso ni se abre una pestaña nueva', async () => {
  const e = entornoTablero(['ocupada']);
  await e.enviar();
  assert.deepEqual(e.llamadas, ['consultar']);
  assert.match(e.avisos.at(-1)[1], /borrador/);
});

test('el reintento reutiliza el enlace preparado sin registrar otro aviso', async () => {
  const e = entornoTablero(['lista', 'ocupada', 'abierta']);
  await e.enviar();
  await e.avisos.at(-1)[2].pulsar();
  assert.deepEqual(e.llamadas, ['consultar', 'post', 'abrir', 'abrir']);
  assert.equal(e.avisos.at(-1)[0], 'ok');
});

test('el tablero conserva su flujo original sin la extensión', async () => {
  const e = entornoTablero();
  await e.enviar();
  assert.deepEqual(e.llamadas, ['nueva', 'post']);
  assert.equal(e.avisos.at(-1)[0], 'ok');
});
