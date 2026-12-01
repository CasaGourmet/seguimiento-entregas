# Contingencia de sitio: guía para el responsable del sistema

Complementa el instructivo de una página para Administración ([instructivo-contingencia.md](instructivo-contingencia.md)).
Esta guía es para quien mantiene el sistema (el **responsable del sistema**) y explica qué hacer cuando el sitio estuvo
caído o falló durante un reparto, y cómo dejar el sistema al día después.

**Principio:** el reparto no depende del sistema. La hoja impresa y WhatsApp siguen siendo el método de respaldo, y el sistema
se pone al día después. Nunca se carga nada a mano mientras el sitio está caído.

> Documento sin nombres de personas ni datos reales. Los ejemplos son ficticios. Nunca pegar acá links con token, claves ni teléfonos.

## 1. Quién avisa a quién

| Quién | Cuándo | A quién | Cómo |
|---|---|---|---|
| Administración o repartidor | El sitio no abre o un link no anda | Responsable del sistema | WhatsApp: hora, qué estaba haciendo y captura si puede |
| Responsable del sistema | Confirma la caída o la descarta | Administración | WhatsApp: "sigan con la hoja" o "ya está andando" |
| Administración | Si un pedido no se entregó | Cliente | WhatsApp, como antes del sistema |
| Administración | Terminó el reparto con el sitio caído | Responsable del sistema | Fotos de las hojas impresas con lo anotado a mano |
| Responsable del sistema | Terminó de pasar lo de papel | Administración | "El día está al día" |

Si el monitor de disponibilidad está configurado (ver [backup/LEEME.md](../backup/LEEME.md), TT-09), el aviso de caída le llega
también por mail al responsable, pero no se espera a eso: el aviso humano sale igual.

## 2. Antes de nada: ¿es el sitio, es la señal o es la base?

1. Abrir `/health` desde otro celular o con otros datos. Debe responder `{"status":"ok","database":"ok"}`.
2. Si responde pero con `database` mal: la base falla. Mirar el servicio **Postgres** en Railway.
3. Si no responde nada: mirar el servicio **app** en Railway (último despliegue, logs). Si el último despliegue acaba de salir, lo más
   probable es ese despliegue: volver al anterior desde Railway.
4. Si el problema es de datos (no de disponibilidad), **no restaurar encima de producción**: la restauración siempre va a una base
   nueva (README, sección "Backup y restauración").

## 3. Qué pasa en el reparto según cuándo se cayó

| Escenario | Qué hace el repartidor | Qué pasa con el sistema |
|---|---|---|
| **A. Caído desde antes de salir** | Sale con la hoja impresa; anota ✔ / ✘ (con motivo) y, en efectivo, si cobró. | Las rutas quedan PROGRAMADAS, sin "Salió". |
| **B. Se cae con la ruta ya en marcha y el repartidor ya abrió su link con señal** | Puede seguir marcando en el celular: las acciones quedan en cola y se envían solas al volver la señal (HU-12). Igual anota en la hoja las paradas que dude. | Al volver, se sincronizan. Revisar `/alertas`: puede haber conflictos (por ejemplo, si el panel corrigió algo mientras tanto). |
| **C. Se cae con la ruta en marcha y el link no se había abierto** | Sigue con la hoja impresa, como en A. | La ruta puede estar EN_CAMINO o PROGRAMADA sin acciones nuevas. |
| **D. Se cae mientras Administración carga el Excel** | No se ve afectado. | La importación pudo no completarse. Al volver, revisar la vista previa de la ruta y volver a cargar el Excel (no pierde lo ya marcado). |

## 4. Poner el sistema al día (recuperación)

Hacerlo **una sola vez por día, con todas las hojas a mano**, y antes de cerrar el día.

1. **Comprobar que el sitio anda** y que Administración sabe que ya volvió.
2. **Juntar las hojas.** Pedir la foto de la hoja de cada repartidor (con lo anotado a mano). Si hay una duda sobre una parada,
   la hoja manda hasta que se aclare con el repartidor.
3. **Revisar `/alertas` primero.** Si hubo escenario B, lo que el repartidor marcó con el celular ya está sincronizado; resolver
   los conflictos ahí ("Marcar como revisado") antes de tocar nada.
4. **Marcar la salida** de cada ruta que haya quedado PROGRAMADA ("Salió"). Sin eso el sistema no permite pasar las paradas a
   entregadas. Esto **no manda ningún aviso**: los avisos "salió" son manuales y se envían uno por uno desde el tablero.
5. **Pasar lo de papel parada por parada**, desde el detalle de cada pedido: "Corregir estado" a *Entregado* o *No entregado*
   (con el motivo de la hoja). Para una ruta donde casi todo se entregó, se puede usar "Marcar el resto como entregado" y corregir
   a mano solo las excepciones: **primero** anotar cuáles son las excepciones, para no dejar una entregada por error.
6. **Cobros en efectivo:** abrir `/cobros` de ese día y completar Sí / No según la hoja. Lo que no se sepa queda "Sin dato"
   (no se inventa un valor).
7. **No entregados:** en `/alertas`, elegir "Reprogramar" o "Vuelve" para cada uno, como en un día normal.
8. **Verificar:** en `/buscar` abrir 2 o 3 pedidos al azar y mirar que el historial muestre el estado y el usuario que lo corrigió.
   Contar que la cantidad de entregados y no entregados del tablero coincida con la de las hojas.
9. **Avisar a Administración:** "el día está al día". Recién ahí se guardan las hojas.

### Lo que NO se hace
- No cargar nada de lo que se hizo en papel mientras el sitio está caído ni "para compensar".
- No restaurar un backup encima de producción.
- No generar de nuevo el link del repartidor si el repartidor ya lo tiene abierto y está sincronizando (lo deja inservible).
- No guardar fotos de las hojas fuera del chat de trabajo ni compartirlas con terceros: tienen datos de clientes. Borrarlas del chat
  cuando el día esté al día, si el equipo así lo decide.

## 5. Avisos a los clientes

- **Lo que ya se entregó no se avisa tarde.** El aviso de "salió" pierde sentido una vez entregado el pedido.
- **Si el aviso de "salió" no llegó a salir y el pedido sigue pendiente,** se envía como siempre desde el tablero ("Enviar").
- **Si un pedido no se entregó,** Administración le avisa al cliente por WhatsApp como antes del sistema; después el responsable
  lo deja como *No entregado* y resuelve "Reprogramar" o "Vuelve".
- **Si el cliente pregunta "¿dónde está mi pedido?" y su link muestra un estado viejo,** Administración responde por WhatsApp con
  lo que dice la hoja; la página se corrige cuando el responsable pasa los datos.

## 6. Si la caída fue larga o no se recupera

- Más de un día sin sitio: seguir con hoja y WhatsApp y **no cargar días atrás en bloque** sin hablarlo antes: hacer la recuperación
  día por día, con las hojas de cada uno.
- Si el sitio vuelve pero faltan datos (por ejemplo, rutas importadas que no están): primero buscar en `/buscar`; si de verdad no están,
  volver a importar el Excel de esa fecha. Solo si hay pérdida real de datos, ver la restauración en una base nueva (README).
- Cualquier decisión de fondo (seguir con el sistema, pasar a papel un tiempo) la toma el responsable con los dueños.

## 7. Simulacro

El plan B se prueba con [simulacro-contingencia.md](simulacro-contingencia.md), con rutas ficticias. Repetirlo si cambia el
instructivo o alguna pantalla mencionada acá.
