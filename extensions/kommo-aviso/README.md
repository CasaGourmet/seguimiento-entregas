# Preparar el aviso de seguimiento en Kommo

Instalá [kommo-aviso.user.js](kommo-aviso.user.js) en Tampermonkey en el perfil de Brave que usa Kommo. También podés copiar su contenido en un nuevo script y guardarlo. Solo se activa en la cuenta de Casa Gourmet al abrir un lead desde **Preparar aviso en Kommo**.

1. En la fila de un pedido P/C con link verificado, elegí **Preparar aviso en Kommo**.
2. En el lead, elegí el destinatario y el chat de WhatsApp correspondiente. Hacé clic en el campo vacío del mensaje. El script escribe `/link seguimiento` una sola vez. Si ya había un borrador, lo deja intacto.
3. Elegí **Link Seguimiento** en las sugerencias de Kommo. Si el atajo no aparece, abrí el selector nativo de plantillas. Revisá el destinatario y la vista previa antes de confirmar el envío en Kommo.
4. Después de enviarlo, volvé a la fila y usá **Registrar envío**. Esa confirmación actualiza el historial y descuenta el aviso del resumen.

La [ayuda de Kommo sobre plantillas](https://support.kommo.com/docs/create-and-use-chat-templates) describe el selector nativo y el atajo con barra. La [guía del widget de Kommo](https://developers.kommo.com/docs/widgets-tutorial) requiere que el chat ya esté abierto para desplegar sugerencias. No se encontró una opción documentada que abra el lead desde otro sistema y deje seleccionada una plantilla en un chat concreto.

Si el editor cambia, el script deja la preparación en manos del operador. El script no usa tokens, no llama a APIs, no acciona botones de plantilla o envío y no registra envíos en el tablero.
