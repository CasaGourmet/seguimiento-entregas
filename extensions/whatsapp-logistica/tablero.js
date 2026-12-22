window.addEventListener('cg-whatsapp-disponible', (evento) => {
  if (chrome.runtime?.id) evento.preventDefault();
});

window.addEventListener('cg-whatsapp-solicitud', async (evento) => {
  if (typeof evento.detail !== 'string') return;
  let solicitud;
  try {
    solicitud = JSON.parse(evento.detail);
  } catch {
    return;
  }
  if (!solicitud || typeof solicitud.id !== 'string') return;

  let estado;
  try {
    estado = await chrome.runtime.sendMessage(solicitud);
  } catch {
    estado = 'error';
  }
  window.dispatchEvent(new CustomEvent('cg-whatsapp-respuesta', {
    detail: JSON.stringify({id: solicitud.id, estado}),
  }));
});
