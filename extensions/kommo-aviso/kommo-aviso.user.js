// ==UserScript==
// @name         Casa Gourmet - Preparar aviso en Kommo
// @namespace    https://github.com/CasaGourmet/seguimiento-entregas
// @version      1.0.1
// @description  Escribe el atajo de la plantilla en el chat elegido por el operador.
// @match        https://casagourmetonline.kommo.com/leads/detail/*
// @match        https://casagourmetonline.kommo.com/chats/*/leads/detail/*
// @run-at       document-start
// @grant        none
// @noframes
// ==/UserScript==

(() => {
  'use strict';

  const marca = '#cg-preparar-aviso';
  const comando = '/link seguimiento';
  const rutaLead = /^\/(?:chats\/\d+\/)?leads\/detail\/(\d+)\/?$/;
  const selectorEditor = 'textarea, [contenteditable="true"], [contenteditable="plaintext-only"]';
  const origen = 'https://casagourmetonline.kommo.com';
  const lead = location.pathname.match(rutaLead)?.[1];
  if (location.origin !== origen || location.hash !== marca || !lead) return;

  function finalizar() {
    document.removeEventListener('click', preparar, true);
    if (location.hash === marca) {
      history.replaceState(history.state, '', location.pathname + location.search);
    }
  }

  function esEditorDeChat(editor) {
    const formulario = editor.closest('.feed-compose');
    if (!formulario || !editor.getClientRects().length || editor.disabled || editor.readOnly) {
      return false;
    }
    // El compositor de la ficha también puede escribir notas, correos o tareas.
    return /\bChat\s+para\b/i.test(formulario.innerText);
  }

  function tieneBorrador(editor) {
    if (editor.matches('textarea')) return editor.value.length > 0;
    // Un borrador puede tener contenido que no aparece en textContent.
    return Boolean(editor.textContent || editor.querySelector(
      'img, video, audio, a, [contenteditable="false"]'
    ));
  }

  function preparar(evento) {
    if (!evento.isTrusted || evento.button !== 0) return;
    if (location.pathname.match(rutaLead)?.[1] !== lead) {
      finalizar();
      return;
    }
    // Solo el clic del operador en el campo del chat elegido habilita la escritura.
    // Kommo puede mostrar varios canales para un mismo lead.
    const editor = evento.target instanceof Element && evento.target.closest(selectorEditor);
    if (!editor || !esEditorDeChat(editor)) return;
    finalizar();
    if (tieneBorrador(editor)) return;
    if (document.activeElement !== editor && !editor.contains(document.activeElement)) return;
    // La inserción nativa genera el evento de edición y permite deshacer con Ctrl+Z.
    if (!document.execCommand('insertText', false, comando)) return;
    // Kommo abre las sugerencias al soltar la última tecla del atajo.
    editor.dispatchEvent(new KeyboardEvent('keyup', {
      key: 'o', code: 'KeyO', keyCode: 79, which: 79, bubbles: true,
    }));
  }

  document.addEventListener('click', preparar, true);
})();
