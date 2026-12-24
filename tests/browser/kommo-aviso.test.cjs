const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const root = resolve(__dirname, '../..');
const script = readFileSync(resolve(root, 'extensions/kommo-aviso/kommo-aviso.user.js'), 'utf8');
const lead = 'https://casagourmetonline.kommo.com/leads/detail/123';
const marca = '#cg-preparar-aviso';

function kommo({
  url = lead + marca, borrador = '', tipo = 'Chat para', campo = 'textarea', sePuedeInsertar = true,
} = {}) {
  class Editor {
    constructor() {
      this.value = campo === 'textarea' ? borrador : undefined;
      this.textContent = campo === 'textarea' ? '' : borrador;
    }
    closest(selector) {
      return selector === '.feed-compose' ? {
        innerText: tipo,
        querySelector(selector) {
          assert.equal(selector, '.feed-compose__quick-actions-wrapper');
          return {getClientRects: () => [1], click: () => acciones.push('abrir selector')};
        },
      } : this;
    }
    getClientRects() { return [1]; }
    matches(selector) { return selector === campo; }
    querySelector() { return campo === 'imagen'; }
  }
  const editor = new Editor();
  const location = new URL(url);
  const acciones = [];
  const escucha = new Map();
  const document = {
    activeElement: editor,
    addEventListener: (nombre, fn) => escucha.set(nombre, fn),
    removeEventListener: (nombre) => escucha.delete(nombre),
    execCommand: (...argumentos) => {
      acciones.push(argumentos);
      if (sePuedeInsertar) editor.value = argumentos[2];
      return sePuedeInsertar;
    },
  };
  vm.runInNewContext(script, {
    Element: Editor,
    setTimeout: fn => fn(),
    location,
    document,
    history: {replaceState: (_estado, _titulo, url) => {
      assert.equal(url, location.pathname + location.search);
      location.hash = '';
    }},
  });
  return {
    acciones, location,
    clic: (isTrusted = true) => escucha.get('click')?.({isTrusted, button: 0, target: editor}),
  };
}

test('el atajo se escribe solo en el chat elegido y una sola vez', () => {
  const e = kommo();
  e.clic(false);
  assert.equal(e.location.hash, marca);
  assert.deepEqual(e.acciones, []);
  e.location.pathname = '/chats/456/leads/detail/123';
  e.clic();
  e.clic();
  assert.deepEqual(e.acciones, [
    ['insertText', false, '/link seguimiento'],
    'abrir selector',
  ]);
  assert.equal(e.location.hash, '');
});

test('no solicita sugerencias si no se pudo insertar el atajo', () => {
  const e = kommo({sePuedeInsertar: false});
  e.clic();
  assert.deepEqual(e.acciones, [['insertText', false, '/link seguimiento']]);
});

test('preserva borradores en editores de texto y enriquecidos', () => {
  for (const datos of [
    {borrador: 'Pendiente de revisar'},
    {borrador: ' ', campo: 'textarea'},
    {borrador: 'Borrador enriquecido', campo: 'div'},
    {campo: 'imagen'},
  ]) {
    const e = kommo(datos);
    e.clic();
    assert.deepEqual(e.acciones, []);
    assert.equal(e.location.hash, '');
  }
});

test('no interviene en notas, en otro lead ni al navegar sin la acción del tablero', () => {
  const otroLead = kommo();
  otroLead.location.pathname = '/leads/detail/124';
  for (const e of [
    otroLead, kommo({tipo: 'Nota'}), kommo({url: lead}),
    kommo({url: lead.replace('casagourmetonline', 'otra-cuenta') + marca}),
  ]) {
    e.clic();
    assert.deepEqual(e.acciones, []);
  }
});

function tablero() {
  const fuente = readFileSync(resolve(root, 'src/seguimiento/api/tablero.py'), 'utf8');
  const extraer = (inicio, fin) => fuente.slice(fuente.indexOf(inicio), fuente.indexOf(fin));
  const solicitudes = [];
  const el = (tag, texto) => ({
    tag, texto, hijos: [], dataset: {}, eventos: {},
    get firstChild() { return this.hijos[0]; },
    appendChild(nodo) { this.hijos.push(nodo); },
    addEventListener(tipo, fn) { this.eventos[tipo] = fn; },
    setAttribute() {},
  });
  let acepta = false;
  const contexto = vm.createContext({
    URL, el, enCurso: new Set(), csrf: 'prueba', ultimosDatos: {},
    window: {confirm: () => acepta}, mostrarMensaje() {}, limpiarMensaje() {}, dibujar() {},
    enviarAviso: () => solicitudes.push('WhatsApp'),
    fetch: async (url, opciones) => {
      solicitudes.push([url, opciones.method, opciones.headers['X-CSRF-Token']]);
      return {ok: true};
    },
    cargar: async () => {},
  });
  vm.runInContext(
    extraer('async function cambiarAviso(', 'async function copiarDeParada(') +
    extraer('function avisoKommo(', 'function celdaLink(') +
    extraer('function celdaAviso(', 'const COLUMNAS'),
    contexto,
  );
  const botones = datos => {
    contexto.p = {id: 123, estado: 'EN_CAMINO', aviso: 'PENDIENTE', aviso_pendiente: true, ...datos};
    return vm.runInContext('celdaAviso(p)', contexto).hijos[1].hijos;
  };
  return {botones, solicitudes, aceptarConfirmacion: () => { acepta = true; }};
}

test('abrir el lead no registra el envío, que requiere otra acción y confirmación', async () => {
  const t = tablero();
  const [abrir, registrar, omitir] = t.botones({
    grupo: 'AUTOMATICO', kommo: {estado: 'VERIFICADO', url_lead: lead},
  });
  assert.equal(abrir.tag, 'a');
  assert.equal(abrir.href, lead + marca);
  assert.equal(abrir.target, '_blank');
  abrir.eventos.click();
  assert.equal(omitir.texto, 'No avisar');
  await registrar.eventos.click();
  assert.deepEqual(t.solicitudes, []);
  t.aceptarConfirmacion();
  await registrar.eventos.click();
  assert.deepEqual(t.solicitudes, [['/api/panel/avisos/paradas/123/confirmar-kommo', 'POST', 'prueba']]);
});

test('conserva el WhatsApp manual para M/R y para un P/C sin verificación', () => {
  const t = tablero();
  for (const [grupo, estado] of [['MANUAL', 'NO_APLICA'], ['AUTOMATICO', 'PENDIENTE']]) {
    const botones = t.botones({grupo, kommo: {estado, url_lead: lead}});
    assert.deepEqual(botones.map(b => b.texto), ['Abrir WhatsApp', 'No avisar']);
    botones[0].eventos.click();
  }
  assert.deepEqual(t.solicitudes, ['WhatsApp', 'WhatsApp']);
});
