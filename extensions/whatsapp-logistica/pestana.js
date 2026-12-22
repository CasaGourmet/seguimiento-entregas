const ORIGEN_TABLERO = 'https://disciplined-wisdom-production-38423fbb.up.railway.app';
const ORIGEN_WHATSAPP = 'https://web.whatsapp.com';
let operaciones = Promise.resolve();

function enOrden(accion) {
  const resultado = operaciones.then(accion);
  operaciones = resultado.catch(() => {});
  return resultado;
}

function leerURL(valor, origen) {
  if (typeof valor !== 'string') return null;
  try {
    const url = new URL(valor);
    return url.origin === origen && !url.username && !url.password ? url : null;
  } catch {
    return null;
  }
}

function urlDeAviso(valor) {
  const url = leerURL(valor, ORIGEN_WHATSAPP);
  if (!url || url.pathname !== '/send' || url.hash) return null;
  const params = url.searchParams;
  if (!/^549\d{10}$/.test(params.get('phone') ?? '') || !params.get('text')) return null;
  if (params.size !== 2) return null;
  return url.href;
}

async function guardarPestana(tabId) {
  const {pestanaLogistica} = await chrome.storage.session.get('pestanaLogistica');
  if (pestanaLogistica !== undefined && pestanaLogistica !== tabId) {
    await chrome.action.setBadgeText({tabId: pestanaLogistica, text: ''}).catch(() => {});
  }
  await chrome.storage.session.set({pestanaLogistica: tabId});
  await chrome.action.setBadgeText({tabId, text: 'OK'}).catch(() => {});
}

// Se ejecuta únicamente en la pestaña elegida. Solo devuelve el estado del editor.
function editorLibre() {
  if (!document.querySelector('#pane-side') || document.querySelector('[role="dialog"], dialog[open]')) {
    return false;
  }
  const chat = document.querySelector('#main');
  if (!chat) return true;

  const editor = chat.querySelector('footer [contenteditable="true"][role="textbox"]');
  return !!editor && !editor.textContent.trim() && !editor.querySelector('img, video, audio');
}

async function preparar(solicitud, ventanaDelTablero) {
  const url = solicitud.accion === 'abrir' ? urlDeAviso(solicitud.url) : null;
  if (solicitud.accion === 'abrir' && !url) return 'error';

  const {pestanaLogistica} = await chrome.storage.session.get('pestanaLogistica');
  if (pestanaLogistica === undefined) return 'seleccionar';
  const pestana = await chrome.tabs.get(pestanaLogistica).catch(() => null);

  if (pestana) {
    if (!leerURL(pestana.url, ORIGEN_WHATSAPP)) return 'seleccionar';
    if (pestana.pendingUrl || pestana.status !== 'complete') return 'ocupada';
    const [editor] = await chrome.scripting.executeScript({
      target: {tabId: pestana.id}, func: editorLibre,
    });
    if (editor?.result !== true) return 'ocupada';
  }
  if (!url) return 'lista';

  const abierta = pestana
    ? await chrome.tabs.update(pestana.id, {url, active: true})
    : await chrome.tabs.create({windowId: ventanaDelTablero, url, active: true});
  if (!pestana) await guardarPestana(abierta.id);
  await chrome.windows.update(abierta.windowId, {focused: true}).catch(() => {});
  return 'abierta';
}

chrome.action.onClicked.addListener((pestana) => {
  enOrden(() => leerURL(pestana.url, ORIGEN_WHATSAPP)
    ? guardarPestana(pestana.id)
    : chrome.action.setBadgeText({tabId: pestana.id, text: 'WA'})).catch(() => {});
});

chrome.runtime.onMessage.addListener((solicitud, origen, responder) => {
  const urlTablero = leerURL(origen.url, ORIGEN_TABLERO);
  if (origen.frameId !== 0 || urlTablero?.pathname !== '/tablero' || !origen.tab) return;
  if (solicitud?.accion !== 'consultar' && solicitud?.accion !== 'abrir') return;

  enOrden(() => preparar(solicitud, origen.tab.windowId)).then(responder, () => responder('error'));
  return true;
});
