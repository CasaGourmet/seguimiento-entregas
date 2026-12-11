> Copia en Markdown del Google Doc *SRS - Seguimiento de entregas Casa Gourmet* (exportada el 20/11/2026).
> La fuente de verdad sigue siendo el Google Doc; si cambia, se actualiza esta copia en un PR.
> Único cambio respecto del original: el teléfono de ejemplo del CA de búsqueda (§12.6) se reemplazó por uno ficticio.

# Especificación de Requisitos de Software (SRS)

## Sistema de seguimiento de entregas — Casa Gourmet

|  |  |
| :-: | :-: |
| Campo | Valor |
| Versión | 1.0 (aprobada) |
| Fecha | 19/11/2026 |
| Autor | Tobias Locastro |
| Aprobación | Dueños de Casa Gourmet (Fede, Añu y Andrés) y Alejo como usuario principal — aprobada el 19/11/2026: Tobias y Alejo revisaron la §20 y confirmaron D1–D13; los dueños dieron el visto bueno (sin revisar el detalle técnico) |
| Norma de referencia | ISO/IEC/IEEE 29148:2018 (adaptada) |
| Estado | Aprobada. Los cambios de requisitos se registran en el historial y se avisa a Alejo. |

### Historial de cambios

|  |  |  |
| :-: | :-: | :-: |
| Versión | Fecha | Cambio |
| 0.1 | 19/11/2026 | Primera versión, a partir de las decisiones Q1–Q40 de la entrevista de requisitos. |
| 0.2 | 19/11/2026 | Se suman los dueños (Fede, Añu y Andrés) como interesados y aprobadores; Fede como referente del proyecto. |
| 0.3 | 25/11/2026 | TT-10: corregir estado ya no pide motivo (RF-31, CU-10); el deshacer del repartidor tolera 30 s en el servidor y solo vale sobre su propia acción (CU-15); clave `id_accion` para reintentos sin duplicar (CU-17, §16). |
| 0.4 | 26/11/2026 | HU-02b: el importador acepta las variantes reales de la hoja de ruta (19 a 26/11). Se ignoran con aviso las solapas que no son una ruta (RN-01); título flexible, con salida y cantidad de entregas opcionales (RN-02); "Dirección" vale como "Dirección para entrega" (RN-03); Orden 0 permitido para un viaje previo y las filas sin comprobante se saltean con advertencia (RN-04 a RN-06). |
| 0.5 | 26/11/2026 | HU-04: al registrar la salida, la primera parada abierta es la de menor orden guardado (CU-05, RN-12, RF-12). Se documentan los eventos de salida manual y automática, y la nota de no entrega pasa a ser un campo purgable de la parada (RF-13, RN-18). |
| 0.6 | 27/11/2026 | HU-05: se define cómo se reimporta una ruta (CU-03, RF-08, RF-09). Los cambios de datos de una parada que sigue en la hoja quedan como un evento sin cambio de estado (origen IMPORTACION, con los nombres de los campos y sin datos personales). Una parada nueva en una ruta que ya salió nace EN_CAMINO (§10.2). Si la ruta ya salió y hay cambios, se pide una confirmación adicional; el mismo archivo no pide nada. Las paradas quitadas se corren al final del orden si otra fila usa su número. |
| 0.7 | 01/12/2026 | TT-07: la purga corre a las 02:45 ART (antes del backup de las 03:00). El día 60 se conserva y se purga desde el 61. Los links no necesitan tarea: vencen solos en cada acceso (RN-15). Los datos purgados siguen cifrados en los backups hasta 7 días más (RN-18). |
| 0.8 | 01/12/2026 | TT-08: el login responde igual con clave mala, usuario inexistente y usuario bloqueado, y tiene tope de 10 intentos por minuto por IP (RF-03). La app redirige http a https y manda HSTS cuando hay un proxy propio (RNF-15); toda respuesta lleva cabeceras de seguridad y `noindex` (RNF-19); `/docs`, `/redoc` y `/openapi.json` están cerrados; los logs no incluyen el detalle de las excepciones (RNF-25). |
| 0.9 | 03/12/2026 | Tipo de cliente: la hoja de ruta trae una columna opcional "Tipo" (P, C, M, R) que separa los avisos automáticos (P, C) de los manuales (M, R, sin clasificar) (RN-21). |
| 0.10 | 03/12/2026 | HU-13c, link desde el día anterior: con la ruta todavía sin salir se puede mandar el aviso de "en preparación" con el link de seguimiento; es el único mensaje y el mismo link pasa solo a "salió", "llegando" y "entregado" (RN-22). PROGRAMADA se ve como "Tu pedido está en preparación", sin franja. Un link de parada abierta vence 3 días después del día de la ruta (RN-15). Si el pedido se quita o no se entrega y vuelve a salir otro día, conserva su link. |
| 0.11 | 03/12/2026 | HU-22, "Voy a esta": el repartidor puede elegir a mano cuál es la próxima parada (CU-14b, RN-12 bis). LLEGANDO sigue siendo automático; la elección vale hasta que se cierra otra parada. |
| 0.12 | 09/12/2026 | Importador tolerante (hoja real del 09/12): "Hora" vale como "Hora aprox." (RN-03); la Fecha puede venir como dd/mm sin año, y el año se toma de las otras filas o, si ninguna lo trae, del día de la importación, con advertencia (RN-04); la localidad también se toma después de la última coma de la dirección cuando no hay " - " (RN-14). |
| 0.13 | 09/12/2026 | Los avisos al cliente y el link del repartidor abren WhatsApp Web (https://web.whatsapp.com/send) en vez de wa.me, que abría WhatsApp Desktop, la app instalada en la PC, que no es el WhatsApp de Casa Gourmet (§14.2, CU-06, CU-07). Sigue siendo un solo mensaje por cliente (RN-22). El botón "Escribinos por WhatsApp" de la página del cliente sigue con wa.me. |
| 0.14 | 09/12/2026 | Sonido de avisos en el tablero (RF-11 bis): con la pestaña abierta, aunque esté atrás o minimizada, suena cuando cambia una parada o una ruta; varios cambios juntos dan un solo sonido. El título de la pestaña cuenta los cambios sin ver. Opcional: cartel del navegador con el detalle. |
| 0.15 | 09/12/2026 | Copiar el link y el mensaje de aviso desde el tablero (RF-24 bis, CU-07 FA-3): cuando el teléfono falta o está mal cargado, cada parada del tablero tiene "Copiar link" y "Copiar mensaje". El mensaje es el mismo texto que arma el botón de WhatsApp (RN-16, RN-22); copiarlo no marca el aviso como enviado. El link es el único de la parada (RN-22) y solo lo ve el panel, al apretar el botón: no viaja en el tablero ni en la URL de la petición (RNF-17). |
| 0.16 | 10/12/2026 | Paradas sin comprobante (hoja real del 10/12): ya no se saltean. Se cargan igual con un código provisorio SCddmm-repartidor-orden y una advertencia; si les falta la fecha vale la del título, y la razón social, la dirección o una hora que no se entiende se completan o se omiten con advertencia en vez de error (RN-04, RN-06). Ya no es error que ninguna fila tenga comprobante. |
| 0.17 | 10/12/2026 | Próximas paradas en Google Maps (RF-21 bis, pedido del repartidor): la vista del repartidor tiene "Abrir en Maps las próximas N paradas", que carga de una sola vez hasta 10 paradas abiertas (9 intermedias más el destino, el máximo de Google Maps) en el orden de la hoja, con la "Llegando" primero; sin origen, sale desde donde está el celular. Al tocarlo de nuevo trae las siguientes que quedan. Las paradas sin dirección no van y se nombran; registrar Entregado o No entregado sigue siendo en la vista. |
| 0.18 | 11/12/2026 | Destino de Google Maps (RF-21, hoja real del 11/12: "Cómo llegar" llevó a una calle de nombre parecido en Hurlingham): el destino va sin piso, departamento ni UF, sin repetir la localidad que trae la dirección, y CABA se escribe "Ciudad Autónoma de Buenos Aires, Argentina" (sin "Buenos Aires" de provincia). La vista sigue mostrando la dirección completa. |

## 1. Introducción

### 1.1 Propósito

Este documento define **qué debe hacer** el sistema de seguimiento de entregas de Casa Gourmet y **cómo debe comportarse**, antes de empezar a construirlo. Es la referencia para:

  - armar el backlog en Trello (cada tarjeta referencia uno o más RF-xx / RNF-xx);
  - decidir si una funcionalidad está terminada (cada requisito tiene un criterio de aceptación verificable);
  - validar el MVP con Alejo y los repartidores.

### 1.2 Alcance

**Nombre del producto:** Seguimiento de entregas Casa Gourmet (nombre de trabajo).

**Qué hace el sistema:**

1.  Recibe la hoja de ruta del día (el Excel "RUTA" que Alejo ya arma) y crea las rutas y las paradas.
2.  Le da a cada repartidor un link (sin app ni usuario) para marcar cada entrega como entregada o no entregada, y que funciona sin señal.
3.  Le da a cada cliente un link de seguimiento que muestra el estado de su pedido.
4.  Le permite a administración enviar el aviso de "tu pedido salió" por WhatsApp con un clic, consultar el estado de cualquier pedido, resolver entregas fallidas y ver qué se cobró en efectivo.

**Qué NO hace** (detalle en la sección 18):

  - No reemplaza ni modifica Bondarea, y no lee datos de Bondarea de forma automática.
  - No arma ni optimiza el recorrido: el orden lo decide Alejo en el Excel.
  - No envía mensajes de WhatsApp por sí solo: los envía una persona desde el WhatsApp de Casa Gourmet.
  - No registra montos de dinero, solo si se cobró o no.
  - No muestra la ubicación GPS del repartidor.

### 1.3 Definiciones y siglas

|  |  |
| :-: | :-: |
| Término | Definición |
| **Excel RUTA** | Archivo .xlsx que Alejo genera desde el reporte de Bondarea y edita a mano. Cada solapa es la ruta de una camioneta. Formato exacto en §14.1. |
| **Ruta** | Recorrido de una camioneta en una fecha. Corresponde a una solapa del Excel RUTA. |
| **Parada** | Un pedido dentro de una ruta, con su orden de visita. Un mismo pedido puede tener varias paradas en distintas fechas (si se reprograma). |
| **Pedido** | Una venta identificada por su **comprobante**. |
| **Comprobante** | Identificador del pedido que aparece al principio de la columna "Comentario" (por ejemplo FB0010-00009001, FA0010-00008001, NOP0999-00090001). |
| **Repartidor** | Persona que hace la ruta. Es tercerizado (Sergio, fijo, o choferes de Transportes MyM). No tiene usuario en el sistema. |
| **Usuario del panel** | Persona de Casa Gourmet con usuario y contraseña (Alejo, Tobias, quien atiende el WhatsApp). |
| **Link del repartidor** | URL secreta que da acceso a una ruta. Vence a las 23:59 del día de la ruta. |
| **Link de seguimiento** | URL secreta que da acceso al estado de una parada, para el cliente. |
| **Aviso** | Mensaje de WhatsApp al cliente con la franja horaria y el link de seguimiento. |
| **Franja** | Rango horario de llegada que se le informa al cliente, calculado según RN-10. |
| **Evento** | Registro inmutable de un cambio de estado (quién, cuándo, de qué estado a cuál). |
| **Salió** | La ruta salió del local; las paradas pasan a EN_CAMINO. |
| **PWA** | \*Progressive Web App\*: página web que se puede usar sin conexión gracias a un \*service worker\*. |
| **MVP** | Producto mínimo viable (sección 17). |
| **ART** | Hora de Argentina (zona America/Argentina/Buenos_Aires, UTC−3). |
| **MoSCoW** | Prioridad: **M** (\*Must\*, debe), **S** (\*Should\*, debería), **C** (\*Could\*, podría), **W** (\*Won't\*, no en esta versión). |

### 1.4 Referencias

  - ISO/IEC/IEEE 29148:2018, *Requirements engineering*.
  - Ley 25.326 de Protección de Datos Personales (Argentina).
  - Informes de investigación sobre el sistema de envíos de Mercado Libre (Claude, ChatGPT y Gemini, noviembre de 2026), usados como referencia conceptual: orden separada del envío, estados que cambian por eventos físicos, historial de eventos y aviso + consulta.
  - Excel RUTA de muestra: BOCS - Entregas a clientes - 19-11-2026 RUTA .xlsx.
  - Términos de uso de Bondarea (prohíben la recolección automatizada de información).

### 1.5 Cómo leer este documento

Las secciones 2 a 8 describen el **negocio** y no dependen del software. Las secciones 9 a 16 describen el **sistema**. La sección 17 define cómo se decide si el MVP sirve. La sección 20 lista los valores que se fijaron por defecto para evitar ambigüedades y que Alejo o Tobias tienen que confirmar.

## 2. Dominio del problema

### 2.1 La empresa

Casa Gourmet produce y vende comida (viandas, combos y cajas gourmet) a **particulares** y a **comercios** (cafés, bares, restaurantes y almacenes). Opera desde San Fernando (Virreyes).

### 2.2 Cómo entra una venta

  - **Vendedores o administración** cargan una factura de venta en Bondarea.
  - **Tienda web** (casagourmet.com.ar, Tiendanube): la compra llega a Bondarea como carrito y administración la factura.

En los dos casos el pedido queda identificado por un **comprobante**:

|  |  |
| :-: | :-: |
| Prefijo | Significado observado |
| FA | Factura A (comercios con CUIT). |
| FB | Factura B (consumidor final). |
| NOP | Comprobante no fiscal / nota de pedido. |

### 2.3 Cómo se reparte

|  |  |
| :-: | :-: |
| Día | Zona |
| Martes, jueves, viernes y sábado | CABA, San Isidro, Vicente López, San Martín y zona sur |
| Miércoles | Zona norte: Pilar, Escobar, Tigre, San Miguel y alrededores |

  - Hay excepciones: un pedido fuera de zona puede entrar en otro día (por ejemplo, Tigre un sábado por un cumpleaños).
  - Promedio de **25 pedidos por día**, de martes a sábado. Los viernes hay más y pueden salir **dos camionetas**.
  - La ruta sale normalmente **en una sola tanda**, alrededor de las 9:30.
  - Los repartidores son **tercerizados**: Sergio es el fijo, y a veces se suman camionetas de Transportes MyM.

### 2.4 La hoja de ruta

Alejo exporta un reporte de Bondarea a Excel y lo edita: ordena las paradas, agrega la hora aproximada de cada una, agrega QR de Google Maps por tramo y separa una solapa por camioneta. La imprime y se la da al repartidor.

La columna **Comentario** concentra información operativa en texto libre: el comprobante, la forma de pago ("abona en efectivo", "abonado", "transfiere"), restricciones horarias ("antes de 13 hs"), la marca "reprogramado" e indicaciones (portero, guardia, a qué hora abre el comercio).

### 2.5 El problema

1.  Los clientes preguntan **siempre** por WhatsApp o por teléfono dónde está su pedido o a qué hora llega. Administración no lo sabe en el momento: tiene que preguntarle al repartidor.
2.  Casa Gourmet se entera de cómo terminó el reparto recién cuando el repartidor avisa al final. Las entregas fallidas y lo que se cobró se conocen tarde.
3.  Los estados "Despachado" y "Entrega" de Bondarea se cargan después y en tanda: no reflejan lo que pasa durante el día.

## 3. Necesidades del negocio

|  |  |
| :-: | :-: |
| ID | Necesidad |
| NB-01 | Reducir el tiempo que administración dedica a responder "¿dónde está mi pedido?" y "¿a qué hora llega?". |
| NB-02 | Saber durante el día qué pedidos se entregaron, cuáles no y cuál es el próximo. |
| NB-03 | Enterarse de una entrega fallida en el momento, con el motivo, para resolverla el mismo día. |
| NB-04 | Saber qué pedidos "abona en efectivo" se cobraron y cuáles no, para controlar lo que rinde el repartidor. |
| NB-05 | Darle al cliente previsibilidad: que sepa cuándo llega su pedido sin tener que preguntar. |
| NB-06 | Que la herramienta sea de la empresa (código, datos y cuentas) y siga funcionando aunque quien la construyó no esté. |
| NB-07 | No sumarle trabajo al repartidor tercerizado más allá de un toque por entrega, y no depender de que lo use. |

## 4. Objetivos del negocio

Los objetivos son medibles. Los umbrales se fijaron **antes** de ver resultados (ver §17).

|  |  |  |  |  |
| :-: | :-: | :-: | :-: | :-: |
| ID | Objetivo | Indicador | Meta | Necesidad |
| OB-01 | Bajar las consultas de estado | Consultas "¿dónde está?/¿a qué hora llega?" por día de reparto, contra la línea base | −50% o más | NB-01, NB-05 |
| OB-02 | Visibilidad del reparto en el momento | % de entregas de Sergio marcadas por él mismo el mismo día | ≥ 80% | NB-02, NB-07 |
| OB-03 | Exactitud | Avisos enviados al cliente equivocado; estados incorrectos sin corregir al cierre del día | 0 y 0 | NB-02, NB-05 |
| OB-04 | Control de cobranza | Días en que el resumen de cobros coincide con lo que rinde el repartidor | 100% de los días medidos | NB-04 |
| OB-05 | Adopción | Al cabo de 4 semanas de uso, Alejo quiere seguir usándolo y los dueños deciden mantenerlo | Sí | NB-06 |

## 5. Objetivos del proyecto

|  |  |
| :-: | :-: |
| ID | Objetivo |
| OP-01 | Entregar un MVP que permita validar la hipótesis de §17 en 4 semanas de reparto real. |
| OP-02 | Trabajar con Scrum + Kanban: sprints de 1 semana, tablero en Trello con trazabilidad requisito → tarjeta → commit. |
| OP-03 | Código en un repositorio privado de una organización de GitHub de Casa Gourmet, con un dueño de Casa Gourmet (Fede) como propietario y Tobias como administrador. |
| OP-04 | Costo de operación de **US$ 10 por mes o menos**. |
| OP-05 | Dejar documentación suficiente para que otra persona pueda operarlo (instructivo de contingencia) y mantenerlo (README técnico). |
| OP-06 | Servir como pieza de portfolio de Tobias mediante un caso de estudio público **con datos inventados** (el repositorio real es privado). |

## 6. Interesados y actores

### 6.1 Interesados

|  |  |  |
| :-: | :-: | :-: |
| Interesado | Interés | Participación |
| Fede (dueño) | Que la operación sea más ordenada y el cliente esté mejor atendido | Referente del proyecto: es el dueño más interesado. Aprueba el SRS y decide si el MVP sigue |
| Añu (dueña) | Ídem | Aprueba el SRS y decide si el MVP sigue |
| Andrés (dueño) | Ídem | Aprueba el SRS y decide si el MVP sigue |
| Alejo (logística y administración) | Menos consultas, control del reparto y de la cobranza | Usuario principal del panel; valida el SRS y el MVP en el uso diario |
| Administración / quien atiende el WhatsApp | Responder rápido | Usuario del panel |
| Sergio (repartidor fijo) | No perder tiempo en la calle | Usuario del link del repartidor; valida la usabilidad |
| Choferes de Transportes MyM | Ídem, uso eventual | Usuario opcional del link del repartidor |
| Clientes (particulares y comercios) | Saber cuándo llega su pedido | Usuario de la página de seguimiento |
| Tobias | Construirlo, mantenerlo, portfolio | Desarrollador y administrador técnico |

### 6.2 Actores del sistema

|  |  |  |
| :-: | :-: | :-: |
| Actor | Tipo | Cómo se identifica |
| Usuario del panel | Humano | Usuario y contraseña |
| Repartidor | Humano | Link del repartidor (token), sin usuario |
| Cliente | Humano | Link de seguimiento (token), sin usuario |
| Administrador técnico | Humano | Acceso al servidor (línea de comandos) |
| Reloj del sistema | Tiempo | Tareas programadas |

## 7. Procesos del negocio

### 7.1 Proceso actual (AS-IS)

1.  Vendedores o administración facturan el pedido en Bondarea (o llega desde la web y se factura).
2.  Alejo exporta el reporte de entregas a Excel y lo edita (orden, hora aproximada, QR, una solapa por camioneta).
3.  Alejo imprime la hoja y se la da al repartidor.
4.  El repartidor carga la camioneta y sale.
5.  El repartidor visita cada parada; entrega y cobra si corresponde. Si hay un problema, llama a Alejo.
6.  Mientras tanto, los clientes consultan por WhatsApp o por teléfono. Administración no sabe el estado y tiene que preguntarle al repartidor.
7.  Al terminar, el repartidor avisa a Alejo.
8.  Alejo marca los pedidos como entregados en Bondarea, en tanda, y controla lo cobrado.

### 7.2 Proceso propuesto (TO-BE)

1.  **Igual que hoy:** facturación en Bondarea, exportación y edición del Excel RUTA.
2.  **Nuevo:** Alejo sube el Excel al panel. El sistema crea las rutas y las paradas (PROGRAMADA).
3.  **Nuevo:** Alejo genera el link de cada repartidor y se lo manda por WhatsApp. Igual imprime la hoja como respaldo.
4.  **Nuevo:** al salir la camioneta, Alejo marca la ruta como "Salió". Si se olvida, la ruta se marca sola con la primera acción del repartidor.
5.  **Nuevo:** Alejo envía los avisos a los clientes desde el panel, con un clic por pedido.
6.  **Nuevo:** el repartidor toca "Entregado" o "No pude" en cada parada. La parada siguiente pasa sola a LLEGANDO.
7.  **Nuevo:** el cliente ve el estado en su link sin preguntar. Si igual pregunta, administración busca el pedido en el panel y responde en segundos.
8.  **Nuevo:** Alejo resuelve los no entregados (reprogramar o "vuelve") y revisa el resumen de cobros.
9.  **Igual que hoy:** Alejo marca los entregados en Bondarea (fuera del sistema).

## 8. Casos de uso del negocio

|  |  |  |  |
| :-: | :-: | :-: | :-: |
| ID | Caso de uso del negocio | Actores | ¿Lo soporta el sistema? |
| CUN-01 | Vender y facturar un pedido | Cliente, vendedor / administración | No (Bondarea) |
| CUN-02 | Planificar el reparto del día | Alejo | Parcial: el armado sigue en Excel; el sistema lo importa |
| CUN-03 | Despachar el reparto | Alejo, repartidor | Sí |
| CUN-04 | Entregar un pedido | Repartidor, cliente | Sí |
| CUN-05 | Informar el estado de un pedido | Cliente, administración, Alejo | Sí |
| CUN-06 | Resolver una entrega fallida | Alejo, repartidor | Sí |
| CUN-07 | Controlar la cobranza en efectivo | Alejo, repartidor | Sí (solo cobrado sí/no) |

## 9. Casos de uso del sistema

### 9.1 Lista

|  |  |  |  |
| :-: | :-: | :-: | :-: |
| ID | Caso de uso | Actor principal | Prioridad |
| CU-01 | Iniciar sesión | Usuario del panel | M |
| CU-02 | Importar hoja de ruta | Usuario del panel | M |
| CU-03 | Reimportar hoja de ruta | Usuario del panel | M |
| CU-04 | Ver tablero del día | Usuario del panel | M |
| CU-05 | Marcar salida de ruta | Usuario del panel | M |
| CU-06 | Generar link del repartidor | Usuario del panel | M |
| CU-07 | Enviar aviso al cliente | Usuario del panel | M |
| CU-08 | Buscar pedido | Usuario del panel | M |
| CU-09 | Resolver no entregado | Usuario del panel | M |
| CU-10 | Corregir estado | Usuario del panel | M |
| CU-11 | Ver resumen de cobros | Usuario del panel | M |
| CU-12 | Cerrar ruta en tanda | Usuario del panel | M |
| CU-13 | Registrar entrega | Repartidor | M |
| CU-14 | Registrar no entrega | Repartidor | M |
| CU-15 | Deshacer última acción | Repartidor | M |
| CU-16 | Abrir navegación en Maps | Repartidor | M |
| CU-17 | Sincronizar acciones pendientes | Repartidor (automático) | M |
| CU-18 | Consultar seguimiento | Cliente | M |
| CU-19 | Gestionar usuarios | Administrador técnico | M |
| CU-20 | Purgar datos personales | Reloj del sistema | M |
| CU-21 | Vencer links | Reloj del sistema | M |

### 9.2 Especificaciones

Formato: precondiciones, flujo principal (FP), flujos alternativos (FA) y postcondiciones. Las reglas RN-xx están en la sección 11.

#### CU-02 Importar hoja de ruta

  - **Actor:** usuario del panel.
  - **Precondiciones:** sesión iniciada. El archivo es .xlsx.
  - **FP:**

<!-- end list -->

1.  El usuario elige "Importar hoja de ruta" y selecciona el archivo.
2.  El sistema lee cada solapa según RN-01 a RN-05.
3.  El sistema muestra una **vista previa** por solapa: fecha, repartidor, salida, cantidad de paradas, advertencias y, por cada parada, orden, hora, cliente, localidad, forma de pago y teléfono (válido / sin teléfono).
4.  El usuario confirma.
5.  El sistema crea la importación, las rutas, los pedidos que no existían y las paradas en estado PROGRAMADA, con un evento por parada (origen IMPORTACION).

<!-- end list -->

  - **FA-1 (error de formato):** si una solapa no cumple RN-01 a RN-04, el sistema **rechaza el archivo completo**, sin crear nada, y muestra cada error con solapa, fila y motivo.
  - **FA-2 (ya existe una ruta de esa fecha y repartidor):** el sistema sigue por CU-03.
  - **FA-3 (advertencias):** las advertencias (RN-06) no impiden confirmar; se muestran en la vista previa.
  - **Postcondición:** rutas en estado PROGRAMADA. No se guarda el archivo original (RNF-23).

#### CU-03 Reimportar hoja de ruta

  - **Disparador:** CU-02, FA-2. Una ruta se identifica por **fecha + nombre del repartidor** (RN-07).
  - **FP:**

<!-- end list -->

1.  El sistema compara la ruta existente con la nueva solapa, usando el comprobante como clave.
2.  Muestra el resumen: paradas nuevas, paradas que se quitan, paradas con cambios (orden, hora, dirección, teléfono, comentario).
3.  Si la ruta está EN_CAMINO, pide una confirmación adicional: "Esta ruta ya salió. ¿Reemplazarla?".
4.  Al confirmar: las paradas nuevas se crean como PROGRAMADA (o EN_CAMINO si la ruta ya salió); las que siguen se actualizan **conservando su estado y su historial**; las que ya no están pasan a QUITADA (no se borran).

<!-- end list -->

  - **Detalle (v0.6):** el resumen del paso 2 se muestra en la vista previa, antes de confirmar. La confirmación del paso 3 corresponde a una ruta que ya salió (EN_CAMINO o CERRADA) y tiene cambios; importar otra vez el mismo archivo no cambia nada y no la pide. Cada cambio de datos (orden, hora, dirección, teléfono, comentario, cliente, localidad, forma de pago) queda como un evento con el mismo estado antes y después y los nombres de los campos que cambiaron. Si la ruta ya salió, RN-12 se vuelve a aplicar al terminar (quitar o reordenar puede mover la parada LLEGANDO). Una parada QUITADA que vuelve a aparecer es la misma parada, con su historial. Un pedido A_REPROGRAMAR cuyo comprobante aparece en una parada nueva queda con la resolución cerrada (RF-09).

<!-- end list -->

  - **FA-1:** una parada ENTREGADA o NO_ENTREGADA que ya no está en el Excel **no** pasa a QUITADA; se mantiene y se muestra una advertencia.
  - **Postcondición:** cada cambio queda como evento con origen IMPORTACION.

#### CU-05 Marcar salida de ruta

  - **FP:** el usuario autenticado toca "Salió" en una ruta PROGRAMADA y confirma. El sistema pasa la ruta a EN_CAMINO y registra el paso de sus paradas PROGRAMADA a EN_CAMINO con origen PANEL y el usuario que confirmó. Aplica RN-12 con un evento AUTOMATICO para la parada que pasa a LLEGANDO. Una salida ya registrada no se puede repetir.
  - **FA-1 (salida automática):** si la ruta está PROGRAMADA y llega la primera acción válida del repartidor (CU-13 o CU-14), el sistema registra la salida con origen AUTOMATICO antes de aplicar la acción. Guarda ambas operaciones en una sola transacción. El panel indica que la salida fue automática.

#### CU-06 Generar link del repartidor

  - **FP:** el usuario toca "Link del repartidor" en una ruta. El sistema crea un token (RN-15), muestra la URL, un botón "Copiar" y un botón "Enviar por WhatsApp" que abre WhatsApp Web sin número (https://web.whatsapp.com/send?text=…, §14.2) y con el texto de RN-17 cargado.
  - **FA-1 (regenerar):** si ya existía un link, el sistema pregunta si quiere reemplazarlo. El link anterior se revoca al instante.

#### CU-07 Enviar aviso al cliente

  - **Precondiciones:** parada con aviso activo, teléfono válido (RN-09) y sin aviso enviado; además, una de dos (RN-22): **ruta PROGRAMADA** de hoy o de un día futuro y parada PROGRAMADA (aviso de "en preparación"), o **ruta EN_CAMINO** y parada EN_CAMINO o LLEGANDO (aviso de "salió", RN-16).
  - **FP:**

<!-- end list -->

1.  El panel muestra la lista "Avisos de preparación" (ruta sin salir) o "Avisos pendientes" (ruta en camino), en orden de parada.
2.  El usuario toca "Enviar" en una parada.
3.  El sistema crea (o reutiliza) el link de seguimiento de esa parada y abre en una pestaña nueva https://web.whatsapp.com/send?phone=\<teléfono\>\&text=\<mensaje RN-22 o RN-16\> (§14.2).
4.  El sistema registra la fecha y hora del aviso y la parada sale de la lista de pendientes.

<!-- end list -->

  - **FA-1:** el usuario puede tocar "Desmarcar enviado" (el sistema no puede saber si el mensaje se mandó de verdad).
  - **FA-2:** el usuario puede desactivar el aviso de una parada en cualquier momento antes de enviarlo (RN-08).
  - **FA-3:** si el teléfono falta o está mal cargado, el usuario toca "Copiar link" o "Copiar mensaje" en la fila de la parada y lo manda por su cuenta. El sistema crea (o reutiliza) el mismo link de seguimiento de la parada (RN-22) y NO marca el aviso como enviado. "Copiar mensaje" copia el texto completo del aviso que corresponde (RN-16 o RN-22); para una parada ya entregada o no entregada, o de una ruta cerrada, solo hay link. Una parada quitada no tiene link.

#### CU-08 Buscar pedido

  - **FP:** el usuario escribe al menos 3 caracteres. El sistema busca en nombre del cliente (sin distinguir mayúsculas ni acentos, por coincidencia parcial), teléfono (por dígitos, coincidencia parcial) y comprobante, entre las paradas de los últimos 60 días. Muestra hasta 20 resultados, del más reciente al más antiguo, con fecha, ruta, estado, franja y la hora del último evento. Al tocar un resultado se ve el detalle y el historial completo de eventos.

#### CU-09 Resolver no entregado

  - **Precondiciones:** parada NO_ENTREGADA, sin resolver.
  - **FP:** el panel muestra una alerta con cliente, motivo, nota y hora. El usuario elige:

<!-- end list -->

  - **"Reprogramar"**, con fecha prevista opcional: el pedido queda A_REPROGRAMAR. Cuando ese comprobante aparezca en una importación futura, se crea una parada nueva y la resolución se cierra sola.
  - **"Vuelve"**: el pedido queda DEVUELTO.

<!-- end list -->

  - **Postcondición:** se registra un evento de origen PANEL con el usuario y la resolución. Si se indicó una fecha prevista, queda en el historial. La parada conserva NO_ENTREGADA y la alerta deja de estar pendiente.

#### CU-10 Corregir estado

  - **FP:** desde el detalle de una parada, el usuario elige el estado correcto entre las transiciones permitidas por el panel (§10.2) y confirma. Si el destino es NO_ENTREGADA, debe elegir el motivo de CU-14 y completar una nota al elegir "Otro". El sistema registra un evento de origen PANEL con el usuario. Si el estado cambió desde que se abrió el detalle, se rechaza la corrección y se muestra el estado actualizado.

#### CU-12 Cerrar ruta en tanda

  - **FP:** al final del día, el usuario toca "Marcar el resto como entregado" en una ruta. El sistema muestra cuántas paradas EN_CAMINO/LLEGANDO quedan y pide confirmación. Al confirmar, las pasa a ENTREGADA (origen PANEL) con cobro SIN_DATO en las de efectivo, y la ruta pasa a CERRADA si no queda ninguna parada abierta.

#### CU-13 Registrar entrega

  - **Actor:** repartidor, con el link válido.
  - **FP:**

<!-- end list -->

1.  El repartidor toca "Entregado" en una parada EN_CAMINO o LLEGANDO.
2.  Si la parada es EFECTIVO, el sistema pregunta "¿Cobraste?" con los botones "Sí" y "No", que son obligatorios.
3.  El sistema muestra el cambio **al instante** en pantalla, guarda la acción en la cola local y la envía (CU-17).
4.  El servidor registra el evento, pasa la parada a ENTREGADA y aplica RN-12.
5.  Durante 2 minutos se muestra el botón "Deshacer" (CU-15).

#### CU-14 Registrar no entrega

  - Igual que CU-13, pero con "No entregado". El repartidor elige el motivo (No responde / Dirección incorrecta o no encontrada / Rechazó el pedido / Otro). Si elige "Otro", la nota es obligatoria. El panel muestra la alerta de CU-09.

#### CU-14b Elegir la próxima parada ("Voy a esta")

  - **FP:** en una parada abierta que no es la LLEGANDO, el repartidor toca "Voy a esta". La parada pasa a LLEGANDO con origen REPARTIDOR y la que estaba LLEGANDO vuelve a EN_CAMINO con un evento AUTOMATICO, registrado antes, así nunca hay dos LLEGANDO. La pantalla lo muestra al instante y, sin señal, lo guarda en la cola como cualquier otra acción (CU-17). El panel y la página del cliente lo ven sin hacer nada más.
  - **FA-1:** si la ruta todavía no salió, se registra la salida automática primero (CU-05 FA-1).
  - **FA-2:** si la parada ya es la LLEGANDO, no se registra nada. Si ya está cerrada, se rechaza como conflicto (CU-17 FA-1).
  - No tiene "Deshacer": para volver atrás se toca "Voy a esta" en la parada que corresponde. No impide deshacer la última entrega (CU-15).

#### CU-15 Deshacer última acción

  - **FP:** dentro de los 2 minutos desde que el repartidor tocó el botón (según el reloj del celular), toca "Deshacer". Si la acción todavía no se envió, se borra de la cola. Si ya se envió, se envía un evento de deshacer y la parada vuelve a EN_CAMINO; RN-12 se recalcula. El servidor verifica el plazo con la hora del celular de las dos acciones (RN-20) y acepta hasta 30 segundos de tolerancia. El repartidor solo deshace su propia acción: si el panel ya corrigió el estado, el servidor la rechaza como conflicto (CU-17 FA-1). El panel corrige siempre, sin plazo (CU-10).

#### CU-17 Sincronizar acciones pendientes

  - **FP:** la app del repartidor envía las acciones en el orden en que se hicieron. Reintenta cada 30 segundos y en cuanto el celular recupera la conexión. Mientras haya acciones sin enviar, muestra "N pendientes de enviar". Cada acción lleva una clave única (`id_accion`, un UUID que genera el celular): si el servidor la recibe repetida, por ejemplo porque se perdió la respuesta, no duplica el evento y responde que ya estaba aplicada.
  - **FA-1 (conflicto):** si el servidor rechaza una acción porque el estado ya cambió (por ejemplo, Alejo la corrigió desde el panel), la acción se descarta, el repartidor ve el estado del servidor y el panel muestra una alerta de conflicto.

#### CU-18 Consultar seguimiento

  - **FP:** el cliente abre su link. Ve el logo y el nombre de Casa Gourmet, el comprobante, la localidad, la fecha, el estado en lenguaje claro (RN-14), la franja y la hora de la última actualización. La página se actualiza sola cada 60 segundos.
  - **FA-1:** si el link venció o no existe, ve "Este link ya no está disponible. Si tenés una consulta, escribinos por WhatsApp", sin dar ningún otro dato.

#### CU-19 Gestionar usuarios

  - **FP:** el administrador técnico crea, desactiva o cambia la contraseña de un usuario con un comando en el servidor. No hay pantalla de usuarios en el MVP.

#### CU-20 Purgar datos personales / CU-21 Vencer links

  - **FP:** una tarea diaria (02:45 ART, antes del backup de las 03:00) aplica RN-18 (purga) con el comando `python -m seguimiento.tareas purgar`. Los links no se marcan: el del repartidor deja de servir a las 23:59:59 ART de la fecha de la ruta y el de seguimiento a los 3 días del estado final (o se reactiva si la parada se reabre), calculado en cada acceso (RN-15), y responde "no disponible" (CU-18 FA-1).
  - **FA-1:** si un día la tarea no corre, la siguiente corrida purga también lo atrasado.

## 10. Modelo de estados

### 10.1 Estados

**Parada** (es lo que ven el panel y el cliente):

|  |  |  |
| :-: | :-: | :-: |
| Estado | Significado | Lo ve el cliente como |
| PROGRAMADA | Está en una ruta que todavía no salió | "Tu pedido está en preparación" (con la fecha de entrega y sin franja, RN-22) |
| EN_CAMINO | La ruta salió | "Tu pedido salió" |
| LLEGANDO | Es la próxima parada del repartidor | "Tu pedido está llegando, sos la próxima entrega" |
| ENTREGADA | Se entregó | "Entregado" |
| NO_ENTREGADA | No se pudo entregar (con motivo) | "Hubo un problema con la entrega. Te vamos a contactar." |
| QUITADA | Se quitó de la ruta al reimportar | "Hubo un cambio en tu entrega. Te vamos a contactar." |

**Ruta:** PROGRAMADA → EN_CAMINO → CERRADA. Pasa a CERRADA sola cuando no le queda ninguna parada EN_CAMINO ni LLEGANDO.

**Resolución del pedido** (solo después de NO_ENTREGADA): NINGUNA → A_REPROGRAMAR | DEVUELTO.

### 10.2 Transiciones permitidas

|  |  |  |  |
| :-: | :-: | :-: | :-: |
| Desde | Hacia | Quién | Condición |
| — | PROGRAMADA | Importación | Alta de la parada |
| PROGRAMADA | EN_CAMINO | Panel / automático / importación | "Salió" (CU-05); o parada nueva que llega por una reimportación a una ruta que ya salió (CU-03) |
| EN_CAMINO | LLEGANDO | Automático | RN-12 |
| EN_CAMINO | LLEGANDO | Repartidor | "Voy a esta" (CU-14b, RN-12 bis) |
| LLEGANDO | EN_CAMINO | Automático | RN-12 eligió otra parada |
| EN_CAMINO, LLEGANDO | ENTREGADA | Repartidor / panel | CU-13, CU-12, CU-10 |
| EN_CAMINO, LLEGANDO | NO_ENTREGADA | Repartidor / panel | Motivo obligatorio |
| ENTREGADA, NO_ENTREGADA | EN_CAMINO | Repartidor (≤ 2 min) / panel | CU-15, CU-10 |
| PROGRAMADA, EN_CAMINO, LLEGANDO | QUITADA | Importación | CU-03 |
| QUITADA | PROGRAMADA o EN_CAMINO | Importación | Vuelve a aparecer en una reimportación del mismo día |
| ENTREGADA | NO_ENTREGADA, y al revés | Panel | CU-10 |

Cualquier otra transición la **rechaza** el servidor con un error explícito.

### 10.3 El estado sale del historial

Cada cambio de estado genera un **Evento** inmutable (§16). El estado de una parada es siempre el estado_nuevo de su último evento válido. Los eventos **no se modifican ni se borran**: una corrección es un evento nuevo.

## 11. Reglas de negocio

|  |  |
| :-: | :-: |
| ID | Regla |
| **RN-01** | **Solapas.** Cada solapa que tiene un título de ruta (RN-02) o un encabezado con la columna Orden es una ruta. Las demás (vacías, o por ejemplo el export "Pedidos Bondarea") se ignoran y la vista previa avisa cuáles. Si ninguna solapa parece una ruta, error. |
| **RN-02** | **Título.** Dentro de las primeras 5 filas debe haber una celda que empiece con Ruta \\\<dd/mm\\\> y diga el repartidor. Se aceptan, sin distinguir mayúsculas y con guion, guion largo o paréntesis como separadores: Ruta 19/11 - Sergio (salida 9:30 lugar) - 26 entregas; Ruta 21/11 — Viernes — Chofer: Sergio — Salida 9:30 de lugar; Ruta 25/11 - Sergio (sale 9:30 de lugar; termina cerca de X) - 12 entregas. El repartidor es lo que sigue a "Chofer:" o "Repartidor:"; si no, la primera parte después de la fecha que no sea un día de la semana. La salida ("salida" o "sale", hora H:MM o H.MM, "de" o "desde" opcional, lugar) y "N entregas" son opcionales. Sin fecha válida o sin repartidor, error. |
| **RN-03** | **Encabezado.** Debe haber una fila con exactamente estas columnas, en este orden: Orden, Hora aprox., Fecha, Razón social, Dirección para entrega, Teléfono, Comentario. "Dirección" vale como "Dirección para entrega", y "Hora" u "Hora aproximada" como "Hora aprox.". La comparación ignora mayúsculas, acentos, espacios sobrantes y el punto final. Si falta alguna, error indicando cuál. |
| **RN-04** | **Filas de datos.** Empiezan debajo del encabezado y terminan en la primera fila cuya columna Orden no es un entero. Todo lo que está debajo (por ejemplo, los QR por tramo) se ignora. Cada fila de datos debe tener: Orden entero ≥ 0 y sin repetir (0 = un viaje previo antes de salir con la ruta) en la solapa; Fecha en formato dd/mm/aa, dd/mm/aaaa, fecha de Excel o dd/mm sin año, igual en todas las filas y coincidente con el día y mes del título (si ninguna fila trae el año, se toma el año que deja la fecha más cerca del día de la importación en hora de Argentina, así una hoja del 02/01 cargada el 31/12 cae en el año siguiente, y la vista previa lo avisa: "la fecha no dice el año: se tomó aaaa"; si alguna fila lo trae, vale para todas); Razón social y Dirección para entrega no vacías; y un **comprobante** en Comentario (RN-05). Una fila sin comprobante (por ejemplo, un trámite o un faltante con remito) se carga igual con un código provisorio SCddmm-repartidor-orden (que no se repite y sirve de identidad al reimportar mientras no cambie el orden) y genera una advertencia; en esa fila, si falta la fecha vale la del título, y si falta la razón social o la dirección, o la hora no se entiende, se completa o se omite con advertencia en vez de error. Hora aprox. es opcional; si está, debe ser H:MM o HH:MM. Cualquier incumplimiento es un error de esa fila. |
| **RN-05** | **Interpretación de Comentario.** (a) **Comprobante:** el primer texto que cumpla \\\\b\\\[A-Z\\\]{2,3}\\\\d{4}-\\\\d{8}\\\\b; si falta, la fila se saltea (RN-04); no se puede repetir dentro del mismo archivo. (b) **Forma de pago** (sin distinguir mayúsculas): contiene "efectivo" → EFECTIVO; si no, contiene "transfiere" o "transferencia" → TRANSFERENCIA; si no, contiene "abonado" → ABONADO; si no, SIN_DATO. (c) **Reprogramado:** contiene la palabra "reprogramado". (d) El comentario **completo** se guarda y se le muestra al repartidor tal cual. |
| **RN-06** | **Advertencias** (no bloquean): la cantidad de paradas no coincide con \\\<N\\\> entregas del título (si el título la dice); el título no dice la hora de salida; una fila sin comprobante que se cargó con código provisorio (y lo que le faltaba); una parada sin teléfono o con teléfono inválido; una parada sin hora aproximada; un comprobante que ya está en otra ruta **no cerrada** de otro día. |
| **RN-07** | **Identidad de la ruta:** fecha de reparto + nombre del repartidor normalizado (sin mayúsculas, acentos ni espacios sobrantes). **Identidad del pedido:** comprobante. |
| **RN-08** | **Aviso activo por defecto** en toda parada con teléfono válido. El usuario lo puede desactivar parada por parada. Sin teléfono válido, el aviso está desactivado y no se puede activar. |
| **RN-09** | **Teléfono válido.** Se quitan los caracteres que no son dígitos. Si empieza con 54, se quita; si después empieza con 9, se quita; si empieza con 0, se quita; si contiene 15 justo después de un código de área de 2 a 4 dígitos y el total es de 12 dígitos, se quita ese 15. El resultado debe tener **exactamente 10 dígitos**. Para WhatsApp se usa 549 + esos 10 dígitos. |
| **RN-10** | **Franja.** Con hora aproximada h: inicio = h − 30 min y fin = h + 90 min, cada uno redondeado al múltiplo de 30 minutos más cercano (los empates, hacia arriba). Ejemplo: 10:50 → 10:30 a 12:30. Sin hora aproximada, la franja es "durante el día". |
| **RN-11** | **Restricciones horarias del comentario** ("antes de 12 hs") **no** modifican la franja; solo se le muestran al repartidor. |
| **RN-12** | **Próxima parada (LLEGANDO).** En cada ruta EN_CAMINO hay como máximo una parada LLEGANDO. (a) Al marcar la salida, pasa a LLEGANDO la parada abierta (EN_CAMINO) de menor orden guardado. Puede ser orden 0 si se guardó, y los huecos de numeración no afectan la elección. (b) Cuando una parada de orden k pasa a ENTREGADA o NO_ENTREGADA, pasa a LLEGANDO la primera parada abierta con orden mayor que k. Si no hay, se elige la primera abierta con orden menor que k. Si no queda ninguna abierta, no queda ninguna LLEGANDO. Si había otra parada LLEGANDO, vuelve a EN_CAMINO. (c) Si se deshace una acción, se recalcula con la misma regla tomando como k la última parada cerrada de la ruta. **RN-12 bis:** si el repartidor eligió una parada con "Voy a esta" (CU-14b) después del último cierre vigente y sigue abierta, esa es la LLEGANDO aunque no le toque por orden. Al cerrarse cualquier parada, vuelve a mandar (b). |
| **RN-13** | **Cobro.** Solo las paradas EFECTIVO tienen cobro (SI / NO / SIN_DATO); las demás, NO_APLICA. Si el repartidor marca "Entregado" en una parada EFECTIVO, tiene que contestar "¿Cobraste?". Si la marca el panel, el cobro queda SIN_DATO y se puede editar. |
| **RN-14** | **Página del cliente.** Muestra: logo y nombre de Casa Gourmet, comprobante, **localidad** (el texto después del último " - " de la dirección; si no hay, el texto después de la última coma, siempre que no tenga números, para no tomar "Depto 4B"; si no hay ninguno, se omite), fecha, estado según §10.1, franja y hora de la última actualización. **No muestra** nombre, dirección completa, teléfono, motivo de no entrega, nombre del repartidor ni datos de otros pedidos. |
| **RN-15** | **Links.** Token aleatorio de al menos 128 bits, en base64url. **Repartidor:** vence a las 23:59:59 ART de la fecha de la ruta, o antes si se regenera. **Seguimiento:** se crea al enviar el primer aviso (desde el día anterior, RN-22) y vence 3 días después de que la parada llegue a ENTREGADA, NO_ENTREGADA o QUITADA; mientras la parada siga abierta, vence 3 días después de las 23:59:59 ART de la fecha de la ruta. Si la parada vuelve a abrirse, rige otra vez el vencimiento de la parada abierta. Si la parada se quitó o no se entregó y el mismo pedido (mismo comprobante) vuelve a salir en otra parada, el link vigente pasa a la parada nueva; el de un pedido entregado nunca. Un link vencido o revocado responde como "no disponible" (CU-18 FA-1). |
| **RN-16** | **Texto del aviso** (aprobado por Alejo el 19/11/2026): ¡Hola {nombre}\\\! Tu pedido de Casa Gourmet ya salió ð Llega hoy {franja}. Podés seguirlo acá: {link}. {nombre} = razón social sin el prefijo "Particular ". {franja} = "entre las HH:MM y las HH:MM" o "durante el día". |
| **RN-17** | **Texto para el repartidor:** Hola {repartidor}, esta es tu ruta de hoy ({N} entregas): {link}. Tocá Entregado o No pude en cada parada. Si te quedás sin señal, igual funciona. |
| **RN-18** | **Purga.** A los 60 días de la fecha de la ruta se borran la dirección, el comentario y la nota de no entrega de la parada. Si el pedido no tiene paradas más nuevas, también se borran su nombre y teléfono. Se conservan comprobante, localidad, fechas, horas, estados, eventos (sin datos personales), forma de pago y cobro. **Borde:** una ruta de hace 60 días se conserva; desde los 61 se purga (igual que la búsqueda de "últimos 60 días"). El día se cuenta en hora de Argentina. El nombre y teléfono del pedido se borran cuando su parada más nueva también cumplió 61 días (un pedido sin paradas, por su fecha de alta). El nombre del repartidor no es dato del cliente y se conserva. Lo borrado sigue cifrado en los backups hasta 7 días más. |
| **RN-19** | **Hora oficial.** Todas las fechas y horas se guardan en UTC y se muestran en ART, en formato 24 h y dd/mm/aaaa. |
| **RN-20** | **Hora de un evento del repartidor.** Se usa la hora del celular (ocurrido_en) si cae entre las 00:00 ART del día de la ruta y la hora de recepción en el servidor; si no, se usa la hora de recepción. Las dos se guardan. |
| **RN-21** | **Tipo de cliente y grupo de aviso.** La hoja de ruta puede traer la columna **Tipo** (se busca por el encabezado "Tipo"; si no hay, la columna B con el encabezado vacío) con una letra: **P** particular, **C** consumidor final, **M** mayorista, **R** revendedor (mayúscula o minúscula, o la palabra completa). Si la columna está vacía, se acepta una marca explícita en el comentario (`[M]`, `(M)` o `Tipo: M`); una letra suelta en el comentario no cuenta. Si la columna y el comentario no coinciden, o la letra no se entiende, la parada queda **sin clasificar**. **Grupo de aviso:** P y C son *automático*; M, R y sin clasificar son *manual* (aviso por WhatsApp Web, RN-16, §14.2). Nunca sale un aviso automático sin una P o una C clara. Falta de tipo es una advertencia de la vista previa, no un error: no impide importar. El tipo se guarda en la parada, se corrige al reimportar y se muestra solo en el panel: ni la página del cliente ni la pantalla del repartidor lo muestran. |
| **RN-22** | **Un solo aviso y un solo link por cliente** (HU-13c). Cuando la hoja se carga con la ruta todavía sin salir (en general, el día anterior), el aviso de la parada es el de **"en preparación"**: ¡Hola {nombre}! Tu pedido de Casa Gourmet está en preparación y lo entregamos {cuándo}. Acá vas a ver cuándo sale y cuándo llega: {link}. {cuándo} = "hoy", "mañana, {día} dd/mm" o "el {día} dd/mm"; sin franja, porque el horario de la hoja todavía puede cambiar. Es el único mensaje: cuando la ruta sale, la parada que ya lo recibió **no** vuelve a "Avisos pendientes" y no recibe el aviso de "salió"; el mismo link muestra "salió" con la franja, "llegando" y "entregado". El aviso de "salió" (RN-16) queda para las paradas que no recibieron el de preparación. No se manda el de preparación a una ruta de un día que ya pasó. Grupo de aviso según RN-21: el envío automático de P y C queda para HU-13b; mientras tanto, todos van por WhatsApp Web (§14.2). |

## 12. Requisitos funcionales

Formato: **ID — Prioridad — Requisito.** Debajo, el criterio de aceptación (**CA**). Todos los requisitos de este apartado son parte del MVP salvo que digan **W**.

### 12.1 Acceso al panel

  - **RF-01 — M — El panel exige usuario y contraseña.** Las páginas del panel y su API responden 401 sin sesión válida.

<!-- end list -->

  - CA: sin iniciar sesión, cualquier URL del panel redirige al login; con credenciales correctas entra; con incorrectas muestra "Usuario o contraseña incorrectos", sin decir cuál de los dos falló.

<!-- end list -->

  - **RF-02 — M — La sesión vence a las 12 horas** o al tocar "Cerrar sesión".

<!-- end list -->

  - CA: una sesión de más de 12 horas redirige al login.

<!-- end list -->

  - **RF-03 — M — Bloqueo por intentos:** 5 intentos fallidos seguidos para un usuario lo bloquean 15 minutos. La pantalla responde lo mismo con clave mala, usuario inexistente o usuario bloqueado (no revela qué usuarios existen) y, además, cada IP tiene un tope de 10 intentos por minuto.

<!-- end list -->

  - CA: el sexto intento dentro de los 15 minutos es rechazado aunque la contraseña sea correcta.

<!-- end list -->

  - **RF-04 — M — Los usuarios se gestionan por comando** (crear, desactivar, cambiar contraseña), con contraseña de al menos 10 caracteres. Todos los usuarios tienen los mismos permisos.

<!-- end list -->

  - CA: los comandos funcionan; un usuario desactivado no puede entrar; una contraseña de 9 caracteres es rechazada.

### 12.2 Importación

  - **RF-05 — M — Importar un .xlsx con una o más solapas** según RN-01 a RN-05, con vista previa antes de confirmar (CU-02).

<!-- end list -->

  - CA: la copia anonimizada (RNF-28) del Excel de muestra del 19/11/2026 se importa sin errores y crea 1 ruta (fecha 19/11/2026, repartidor "Sergio", salida 09:30, 26 paradas), con los comprobantes, formas de pago y horas que tiene el archivo.

<!-- end list -->

  - **RF-06 — M — Rechazo atómico:** si hay un solo error, no se importa nada y se listan todos los errores con solapa, fila y motivo.

<!-- end list -->

  - CA: un archivo sin la columna Teléfono muestra "Solapa 'Hoja 1': falta la columna Teléfono" y no se crea ninguna ruta.

<!-- end list -->

  - **RF-07 — M — Advertencias** según RN-06, visibles en la vista previa y en la ruta.

<!-- end list -->

  - CA: una parada sin teléfono aparece con la advertencia "sin teléfono, no se puede avisar".

<!-- end list -->

  - **RF-08 — M — Reimportación** según CU-03, conservando estados e historial.

<!-- end list -->

  - CA: importar dos veces el mismo archivo no cambia ningún estado ni crea paradas duplicadas; quitar una fila y reimportar deja esa parada QUITADA; agregar una fila crea una sola parada nueva.

<!-- end list -->

  - **RF-09 — M — Pedido reprogramado:** si un comprobante con resolución A_REPROGRAMAR aparece en una importación, se crea una parada nueva vinculada al mismo pedido y la resolución se cierra.

<!-- end list -->

  - CA: el detalle del pedido muestra las dos paradas (la fallida y la nueva) y todo su historial.

### 12.3 Tablero y rutas

  - **RF-10 — M — Tablero del día:** selector de fecha (por defecto, hoy). Por cada ruta: repartidor, salida, estado de la ruta y conteo por estado de parada. Por cada parada: orden, hora, cliente, localidad, estado, pago/cobro, aviso (pendiente / enviado / desactivado / sin teléfono).

<!-- end list -->

  - CA: con la muestra importada y 3 paradas entregadas, el tablero muestra "3 entregadas, 1 llegando, 22 en camino".

<!-- end list -->

  - **RF-11 — M — El tablero se actualiza solo** cada 30 segundos, sin recargar la página.

<!-- end list -->

  - **RF-11 bis — S — Sonido de avisos en el tablero.** Un botón "Activar sonido de avisos" (lo recuerda el navegador) hace que, en cada actualización, si cambió el estado de una parada o de una ruta, apareció una parada nueva o una ruta nueva, suene un aviso corto tipo WhatsApp Web. Los cambios de una misma actualización dan un solo sonido. Solo avisa si no se está mirando el tablero (otra pestaña, otra ventana o minimizado), para no avisar lo que uno mismo acaba de marcar. El título de la pestaña muestra "(N)" con los cambios sin ver hasta volver al tablero. Si el navegador lo permite, además muestra un cartel con hasta 4 cambios ("y N más") que reemplaza al anterior. Límites: necesita la pestaña abierta; el navegador puede demorar hasta ~1 minuto la actualización de una pestaña de fondo; al recargar la página, el sonido vuelve a habilitarse con el primer toque. Avisos con la pestaña cerrada o en el celular quedan fuera de este requisito (ver §18).

<!-- end list -->

  - CA: una entrega registrada por el repartidor aparece en el panel en 30 segundos o menos desde que llega al servidor.

<!-- end list -->

  - **RF-12 — M — Botón "Salió" por ruta** (CU-05), con confirmación.

<!-- end list -->

  - CA: al confirmar "Salió", la parada abierta de menor orden guardado queda LLEGANDO y las demás que estaban PROGRAMADA quedan EN_CAMINO. Con órdenes 2 y 4, la 2 queda LLEGANDO. Una segunda confirmación no genera eventos adicionales.

<!-- end list -->

  - **RF-13 — M — Salida automática** con la primera acción del repartidor (CU-05 FA-1).

<!-- end list -->

  - CA: si la ruta está PROGRAMADA y el repartidor registra la entrega o la no entrega de una parada, los eventos de salida AUTOMATICO se registran antes del resultado de origen REPARTIDOR. El panel indica "Salida registrada automáticamente". Si se rechaza la acción, la ruta sigue PROGRAMADA.

<!-- end list -->

  - **RF-14 — M — Cerrar ruta en tanda** (CU-12).

<!-- end list -->

  - CA: con 5 paradas abiertas, después de confirmar quedan las 5 ENTREGADA y la ruta CERRADA.

### 12.4 Link del repartidor

  - **RF-15 — M — Generar, copiar, regenerar y enviar por WhatsApp el link del repartidor** (CU-06, RN-15, RN-17).

<!-- end list -->

  - CA: al regenerar, el link anterior responde "no disponible" en la siguiente petición.

<!-- end list -->

  - **RF-16 — M — Vista del recorrido:** paradas en orden, cada una con hora aproximada, cliente, dirección completa, teléfono (que se toca para llamar), comentario completo, una etiqueta **"COBRAR EFECTIVO"** destacada si corresponde, estado y botones "Abrir en Maps", "Entregado" y "No pude". La parada LLEGANDO aparece destacada y la pantalla se desplaza hasta ella al abrir.

<!-- end list -->

  - CA: con la muestra, la parada 1 muestra "COBRAR EFECTIVO" y el comentario del portero completo.

<!-- end list -->

  - **RF-17 — M — Registrar entrega** con "¿Cobraste?" obligatorio en EFECTIVO (CU-13, RN-13).

<!-- end list -->

  - CA: en una parada EFECTIVO no se puede cerrar la acción sin elegir Sí o No.

<!-- end list -->

  - **RF-18 — M — Registrar no entrega** con motivo y nota obligatoria si el motivo es "Otro" (CU-14).

<!-- end list -->

  - CA: con motivo "Otro" y sin nota, el botón de confirmar está deshabilitado.

<!-- end list -->

  - **RF-19 — M — Deshacer durante 2 minutos** (CU-15).

<!-- end list -->

  - CA: a los 1:59 el botón existe; a los 2:01 no.

<!-- end list -->

  - **RF-20 — M — Funcionamiento sin conexión** (CU-17): con la ruta ya abierta una vez, el link se puede reabrir sin señal; las acciones se guardan en el celular, se muestran al instante y se envían solas al volver la conexión.

<!-- end list -->

  - CA: en modo avión, marcar 3 entregas muestra "3 pendientes de enviar"; al desactivar el modo avión, el contador llega a 0 y el panel muestra las 3 entregas con su hora del celular.

<!-- end list -->

  - **RF-21 — M — "Abrir en Maps"** abre Google Maps con la navegación hacia \<dirección\>, \<localidad\>, Buenos Aires, Argentina. En el destino la dirección va sin piso, departamento ni UF (confunden a Maps) y CABA se escribe Ciudad Autónoma de Buenos Aires, Argentina.

<!-- end list -->

  - CA: el botón abre la app o la web de Google Maps con el destino cargado.

<!-- end list -->

  - **RF-21 bis — S — "Abrir en Maps las próximas N paradas"** arriba de la vista del repartidor: arma un solo link de Google Maps con hasta 10 paradas abiertas (9 intermedias y el destino; RN-12 bis: la "Llegando" primero, después las demás en el orden de la hoja), cada una como \<dirección\>, \<localidad\>, Buenos Aires, Argentina (RF-21). No lleva origen: Maps sale desde donde está el celular. Las paradas sin dirección se saltean y la pantalla las nombra. Si el link superara los 2.048 caracteres, se sacan las últimas. Se arma en el celular con lo que muestra la vista (incluidas las acciones pendientes de enviar), así que al volver a tocarlo trae las siguientes. Con menos de 2 paradas con dirección no se muestra (queda "Cómo llegar"). Maps no marca nada en el sistema: Entregado y No entregado se siguen registrando en la vista.

<!-- end list -->

  - CA: con 25 paradas abiertas, el botón carga en Maps las paradas 1 a 10 en ese orden; entregadas esas, el mismo botón carga las 11 a 20.
  - Límite: en la app de Google Maps y en la web de escritorio entran 9 paradas intermedias; en el navegador del celular, solo 3 (si el celular no abre la app, Maps puede recortar o ignorar paradas). Ver §14.3.

<!-- end list -->

  - **RF-22 — M — Conflictos de sincronización** según CU-17 FA-1.

<!-- end list -->

  - CA: si Alejo corrige una parada a ENTREGADA mientras el repartidor, sin señal, la marcó como NO_ENTREGADA, al sincronizar la acción del repartidor se rechaza y el panel muestra una alerta de conflicto.

### 12.5 Avisos y seguimiento del cliente

  - **RF-23 — M — Lista de avisos pendientes por ruta** y envío con un clic mediante WhatsApp Web (§14.2) (CU-07, RN-08, RN-16).

<!-- end list -->

  - CA: con la ruta PROGRAMADA, la muestra tiene 24 avisos de preparación; con la ruta EN_CAMINO (y ninguno enviado antes), tiene 24 avisos pendientes (26 paradas, 2 sin teléfono); al tocar "Enviar" en una parada con teléfono 1100000000 y hora 09:55 se abre WhatsApp con el número 5491100000000 y el texto con la franja "entre las 09:30 y las 11:30".

<!-- end list -->

  - **RF-24 — M — Activar o desactivar el aviso por parada** antes de enviarlo.

<!-- end list -->

  - CA: una parada desactivada no aparece en pendientes.

<!-- end list -->

  - **RF-24 bis — S — Copiar el link y el mensaje de aviso** de cada parada desde el tablero (CU-07 FA-3), para mandarlos a mano cuando no hay teléfono válido.

<!-- end list -->

  - CA: en una parada sin teléfono con la ruta EN_CAMINO, "Copiar mensaje" deja en el portapapeles el mismo texto que arma "Enviar" para una parada con teléfono, con el link de seguimiento al final; el aviso sigue sin enviar. El tablero no trae ningún link ni token: se piden recién al apretar el botón, con sesión y CSRF, y la respuesta no se guarda en caché.

<!-- end list -->

  - **RF-25 — M — Página de seguimiento** (CU-18, RN-14, RN-15), con actualización automática cada 60 segundos.

<!-- end list -->

  - CA: la página no contiene, en el HTML ni en la respuesta de la API, la dirección completa ni el teléfono ni el nombre del cliente.

<!-- end list -->

  - **RF-26 — M — Franja** según RN-10 en el aviso y en la página de seguimiento.

<!-- end list -->

  - CA: pruebas automáticas con 10:50 → 10:30–12:30; 09:40 → 09:00–11:00; 16:30 → 16:00–18:00; sin hora → "durante el día".

### 12.6 Consulta, resolución y corrección

  - **RF-27 — M — Búsqueda** por nombre, teléfono o comprobante (CU-08).

<!-- end list -->

  - CA: buscar "maria" encuentra "María"; buscar "0001234" encuentra el teléfono 1100001234; buscar FB0010-00009001 encuentra ese pedido.

<!-- end list -->

  - **RF-28 — M — Detalle de una parada con su historial completo** de eventos: fecha y hora, estado anterior → nuevo, origen y usuario o repartidor.

<!-- end list -->

  - CA: una parada entregada por el repartidor y corregida por Alejo muestra los dos eventos.

<!-- end list -->

  - **RF-29 — M — Alertas de no entrega y de conflicto** en el panel, con contador visible desde cualquier pantalla, hasta que se resuelven (CU-09).

<!-- end list -->

  - CA: un "No entregado" aparece en el contador en 30 segundos o menos; al elegir "Vuelve" desaparece.
  - La bandeja muestra los conflictos de sincronización con parada, acción descartada y hora (RN-20). Al marcar un conflicto como revisado sale del contador. El historial conserva el evento del conflicto y el evento de revisión con el usuario. Reenviar la misma acción rechazada no duplica la alerta.

<!-- end list -->

  - **RF-30 — M — Resolver un no entregado:** "Reprogramar" (con fecha prevista opcional) o "Vuelve" (CU-09).

<!-- end list -->

  - CA: el pedido queda A_REPROGRAMAR o DEVUELTO y se registra un evento.

<!-- end list -->

  - **RF-31 — M — Corregir estado** sin motivo obligatorio, solo con las transiciones de §10.2 (CU-10). Si la corrección es a NO_ENTREGADA, lleva el motivo de CU-14.

<!-- end list -->

  - CA: intentar pasar una parada QUITADA a ENTREGADA desde el panel no es posible.

### 12.7 Cobranzas

  - **RF-32 — M — Resumen de cobros por ruta:** lista de paradas EFECTIVO con cliente, estado y cobro (Sí / No / Sin dato), con los totales de cada uno.

<!-- end list -->

  - CA: con 3 paradas EFECTIVO (Sí, No, Sin dato), el resumen muestra 1 / 1 / 1.

<!-- end list -->

  - **RF-33 — M — Editar el cobro desde el panel** (con evento).

<!-- end list -->

  - **Detalle (HU-17):** el resumen está en `/cobros`, con selector de fecha (por defecto, hoy). Solo las paradas ENTREGADA cuentan en Sí / No / Sin dato; las que siguen abiertas o no se entregaron se muestran aparte («Sin entregar»), porque su cobro todavía no es un dato de lo que rinde el repartidor. Solo se edita el cobro de una entrega en EFECTIVO ya entregada, a Sí, No o Sin dato. Cada cambio real guarda un evento con el mismo estado antes y después, el usuario y los valores anterior y nuevo; repetir el mismo valor no guarda nada. Si el cobro cambió desde que se abrió la pantalla, se avisa y no se pisa.

<!-- end list -->

  - CA: cambiar Sin dato a Sí queda en el historial.

### 12.8 Tareas automáticas y datos

  - **RF-34 — M — Purga diaria** según RN-18.

<!-- end list -->

  - CA: una parada de hace 61 días queda sin dirección ni comentario; una de hace 59 días no cambia.

<!-- end list -->

  - **RF-35 — M — Vencimiento de links** según RN-15.

<!-- end list -->

  - CA: el link del repartidor del día anterior responde "no disponible".

<!-- end list -->

  - **RF-36 — S — Exportar a CSV** las paradas de un rango de fechas (sin datos purgados), para análisis.

<!-- end list -->

  - CA: el CSV abre en Excel con acentos correctos.

### 12.9 Fuera del MVP (W)

  - **RF-37 — W —** Franja calculada con las horas reales de entrega por localidad.
  - **RF-38 — W —** Chatbot que responde consultas de estado.
  - **RF-39 — W —** Envío automático de avisos con la API de WhatsApp Business.
  - **RF-40 — W —** Montos y rendición de caja.

## 13. Requisitos no funcionales

### 13.1 Usabilidad

  - **RNF-01 — M — La vista del repartidor se usa con una mano en un celular de 360 px de ancho:** botones de al menos 48×48 px, texto de al menos 16 px, sin desplazamiento horizontal.

<!-- end list -->

  - CA: revisión en un celular Android de gama media y en el emulador de 360×800.

<!-- end list -->

  - **RNF-02 — M — Registrar una entrega sin efectivo es un toque**, y con efectivo, dos.

<!-- end list -->

  - CA: prueba con Sergio.

<!-- end list -->

  - **RNF-03 — M — Sergio completa una ruta de prueba sin ayuda** después de una explicación de 5 minutos o menos.

<!-- end list -->

  - CA: prueba observada antes del primer día real.

<!-- end list -->

  - **RNF-04 — M — Contraste WCAG 2.1 AA** en las tres interfaces.

<!-- end list -->

  - CA: Lighthouse, accesibilidad ≥ 90.

<!-- end list -->

  - **RNF-05 — M — Idioma español rioplatense** (voseo) en todos los textos.

### 13.2 Rendimiento

  - **RNF-06 — M — Primera carga del link del repartidor en 3 segundos o menos** con 4G (Lighthouse con limitación "Slow 4G").
  - **RNF-07 — M — Las acciones del repartidor se ven en pantalla en 100 ms o menos**, sin esperar al servidor.
  - **RNF-08 — M — El 95% de las respuestas de la API, en 500 ms o menos**, con 100 paradas por día.
  - **RNF-09 — M — La importación de un Excel de 2 solapas y 60 paradas, en 5 segundos o menos.**

### 13.3 Disponibilidad y confiabilidad

  - **RNF-10 — M — Disponible el 99% del tiempo de martes a sábado, de 7:00 a 21:00 ART**, medido con un monitor de disponibilidad externo gratuito.
  - **RNF-11 — M — El servidor no se "duerme":** ninguna petición tarda más de 3 segundos por arranque en frío.
  - **RNF-12 — M — No crítico:** si el sistema no está disponible, el reparto se hace con la hoja impresa y WhatsApp, como hoy. El instructivo de contingencia (RNF-30) lo explica.
  - **RNF-13 — M — No se pierde ninguna acción del repartidor** que se haya mostrado como hecha: o llega al servidor, o queda pendiente en el celular hasta llegar.

<!-- end list -->

  - CA: prueba de cerrar la app con acciones pendientes y volver a abrirla con señal.

<!-- end list -->

  - **RNF-14 — M — Backup diario de la base de datos, conservado 7 días**, con una prueba de restauración documentada antes de salir a producción.

### 13.4 Seguridad

  - **RNF-15 — M — Todo por HTTPS**; HTTP redirige a HTTPS (la app lo hace con la dirección pública configurada y manda HSTS; `/health` queda sin redirigir).
  - **RNF-16 — M — Contraseñas con hash Argon2id o bcrypt**; nunca en texto plano ni en los logs.
  - **RNF-17 — M — Tokens de link** según RN-15; no aparecen en los logs del servidor.
  - **RNF-18 — M — Los links públicos tienen límite de peticiones** (60 por minuto por IP) y respuesta idéntica para un token inexistente y uno vencido.
  - **RNF-19 — M — Las páginas públicas no se indexan** (noindex y robots.txt).
  - **RNF-20 — M — Protección CSRF** en los formularios del panel y cookies de sesión HttpOnly, Secure y SameSite=Lax.
  - **RNF-21 — M — Las dependencias se revisan** con una herramienta automática de vulnerabilidades en cada build.

### 13.5 Privacidad (Ley 25.326)

  - **RNF-22 — M — Datos mínimos:** solo los de la hoja de ruta necesarios para entregar y avisar.
  - **RNF-23 — M — No se guarda el archivo Excel original**, solo los datos extraídos.
  - **RNF-24 — M — Purga a los 60 días** (RN-18).
  - **RNF-25 — M — Los logs no contienen** nombre, teléfono, dirección ni comentario. Los errores no atrapados se registran solo con su tipo, sin el detalle (que puede traer los valores de la fila).
  - **RNF-26 — M — La página del cliente** cumple RN-14.
  - **RNF-27 — M — Las cuentas de hosting y base de datos son de Casa Gourmet**, y los servidores están en una región con proveedor que declare cumplimiento de normas de seguridad (SOC 2 o ISO 27001).

### 13.6 Mantenibilidad y documentación

  - **RNF-28 — M — Pruebas automáticas** del lector de Excel, la interpretación de Comentario, la franja, el teléfono, la máquina de estados y RN-12, con cobertura ≥ 80% en el módulo de dominio, que corren en cada push (GitHub Actions). Los archivos de prueba son copias **anonimizadas** de Excel reales (mismos formatos, comprobantes y estructura, con nombres, teléfonos y direcciones inventados); ningún dato real de clientes entra al repositorio.
  - **RNF-29 — M — README técnico:** cómo levantarlo en local, cómo desplegar, cómo crear usuarios y cómo restaurar un backup.
  - **RNF-30 — M — Instructivo de contingencia de una página** para Alejo: qué hacer si el sistema no anda, si un repartidor no puede abrir el link o si se cargó mal un Excel.
  - **RNF-31 — M — Separación entre dominio e infraestructura:** las reglas RN-xx no dependen del framework web ni de la base de datos (se pueden probar sin servidor).

### 13.7 Compatibilidad y entorno

  - **RNF-32 — M — Repartidor y cliente:** Chrome para Android (últimas 2 versiones) y Safari para iOS 16 o superior.
  - **RNF-33 — M — Panel:** Chrome y Edge de escritorio (últimas 2 versiones), resolución de 1366×768 o mayor.
  - **RNF-34 — M — Zona horaria y formatos** según RN-19.

### 13.8 Costo

  - **RNF-35 — M — Costo mensual de hosting + base de datos + dominio ≤ US$ 10**, a cargo de Casa Gourmet.

## 14. Interfaces externas

### 14.1 Excel RUTA (entrada)

Ejemplo con datos **inventados** (los números de fila son ilustrativos: el lector busca el título y el encabezado según RN-02 y RN-03, no en una fila fija):

|  |  |  |  |  |  |  |  |
| :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| Fila | A | B | C | D | E | F | G |
| 1 |   | Entregas a clientes |   |   |   |   |   |
| 2 |   | Ruta 19/11 - Sergio (salida 9:30 Besares 2063, Virreyes) - 26 entregas |   |   |   |   |   |
| 3 | **Orden** | **Hora aprox.** | **Fecha** | **Razón social** | **Dirección para entrega** | **Teléfono** | **Comentario** |
| 4 | 1 | 09:40 | 19/11/26 | Particular Ana Pérez | Calle Falsa 123, Depto 4B - Martínez | 1100000000 | FB0010-00000001 - abona en efectivo - antes de 12 hs |
| … |   |   |   |   |   |   |   |
| 30 | Ruta 19/11 - Google Maps: … \*(desde acá se ignora)\* |   |   |   |   |   |   |

Las reglas de lectura son RN-01 a RN-06. Desde la v0.4 se aceptan también las variantes reales de título, la columna "Dirección", las solapas que no son rutas (se ignoran) y las filas sin comprobante (desde la v0.16 se cargan con código provisorio y advertencia). Si en el futuro cambia el formato del Excel, el lector se adapta en un solo lugar (el importador) y se actualiza este apartado.

### 14.2 WhatsApp (salida)

  - **Formato:** https://web.whatsapp.com/send?phone=549XXXXXXXXXX\&text=\<mensaje codificado como URL\> (sin `phone` para el link del repartidor, CU-06). Se abre en una pestaña nueva y el envío lo hace una persona con el WhatsApp de Casa Gourmet.
  - **Por qué WhatsApp Web y no wa.me (v0.13):** wa.me abre la app de WhatsApp instalada en la PC (WhatsApp Desktop), que en la PC del panel no es el WhatsApp de Casa Gourmet. El WhatsApp de la empresa se usa en WhatsApp Web. Si WhatsApp Web no tiene sesión iniciada, muestra el código QR y, después de vincular, abre el chat.
  - **Pestaña:** cada envío abre una pestaña nueva. No se puede reutilizar la pestaña de WhatsApp Web que ya está abierta: WhatsApp Web manda `Cross-Origin-Opener-Policy: same-origin-allow-popups` (verificado el 09/12/2026), así que el navegador corta el vínculo con el panel y borra el nombre de la pestaña. WhatsApp Web deja una sola pestaña activa: la anterior muestra "Usar aquí" y se puede cerrar.
  - **Sin cambios para el cliente:** el botón "Escribinos por WhatsApp" de la página del cliente (/s/) sigue con wa.me, porque el cliente la abre en el celular y ahí wa.me abre su app.
  - **No** se usa la API de WhatsApp Business en el MVP.

### 14.3 Google Maps (salida)

  - https://www.google.com/maps/dir/?api=1\&destination=\<dirección codificada\>.
  - Próximas paradas (RF-21 bis): https://www.google.com/maps/dir/?api=1\&destination=\<última\>\&waypoints=\<parada 1\>|…|\<parada 9\>, todo codificado. Máximo según la documentación de Maps URLs: 9 intermedias en la app y en la web de escritorio, 3 en navegadores de celular; 2.048 caracteres por link.

### 14.4 Bondarea

  - **Sin interfaz.** La única relación es el Excel que exporta una persona. El sistema no se conecta a Bondarea ni lee nada de Bondarea.

### 14.5 API interna

  - REST/JSON sobre HTTPS, documentada con OpenAPI (generada por el framework). Tres grupos de endpoints: /api/panel/ *(requiere sesión), /api/repartidor/{token}/* y /api/seguimiento/{token}.

## 15. Arquitectura: diagrama de componentes

|  |  |  |
| :-: | :-: | :-: |
| Componente | Responsabilidad | Requisitos |
| Panel web | Interfaz de administración (PC) | RF-01–RF-36 |
| App del repartidor (PWA) | Recorrido, acciones, funcionamiento sin conexión | RF-15–RF-22, RNF-01–RNF-07, RNF-13 |
| — Service Worker | Guarda la ruta para abrirla sin señal | RF-20 |
| — Cola offline (IndexedDB) | Guarda y reenvía las acciones | RF-20, RF-22, RNF-13 |
| Página de seguimiento | Estado del pedido para el cliente | RF-25, RF-26 |
| API HTTP (FastAPI) | Punto de entrada; valida y delega | RNF-08, RNF-15–RNF-20 |
| Autenticación y sesiones | Login, bloqueo, sesiones | RF-01–RF-04 |
| Importador de hojas de ruta | Lee y valida el Excel; vista previa; reimportación | RF-05–RF-09, RN-01–RN-07 |
| Intérprete de Comentario | Comprobante, forma de pago, reprogramado | RN-05 |
| Gestor de rutas y paradas | Rutas, paradas, salida, cierre en tanda | RF-10–RF-14 |
| Motor de estados | Transiciones válidas, eventos, RN-12 | §10, RF-28, RF-31 |
| Generador de avisos | Texto del aviso y link de WhatsApp Web | RF-23, RF-24, RN-16 |
| Cálculo de franja | RN-10 | RF-26 |
| Cobranzas | Cobro por parada y resumen | RF-32, RF-33 |
| Accesos por token | Creación, validación, vencimiento de links | RF-15, RF-35, RN-15 |
| Tareas programadas | Purga y vencimientos | RF-34, RF-35 |
| PostgreSQL | Persistencia; backup diario | RNF-14 |

**Decisión de stack** (de la entrevista): backend en **FastAPI + PostgreSQL**. El frontend se define en el diseño técnico; la propuesta es Vite + TypeScript, igual que en LYW. El proveedor de hosting se elige en el Sprint 0 con la condición de RNF-11 y RNF-35.

## 16. Modelo de dominio

  - **Pedido** (identificado por comprobante) tiene una o más **Paradas** (una por cada vez que salió en una ruta).
  - **Ruta** (fecha + repartidor) contiene **Paradas** ordenadas.
  - **Evento** es inmutable y pertenece a una Parada; de ahí sale su estado (§10.3). Si viene de una acción del celular, guarda su `id_accion` (único).
  - **LinkAcceso** da acceso a una Ruta (repartidor) o a una Parada (seguimiento).
  - **Importacion** registra quién subió qué y cuándo (sin guardar el archivo).
  - Los campos marcados \<\<purgable\>\> se borran según RN-18.

## 17. MVP: hipótesis y validación

### 17.1 Problema

Los clientes consultan constantemente el estado de su pedido, y Casa Gourmet no conoce el avance del reparto hasta el final del día.

### 17.2 Hipótesis

*Si cada cliente recibe un aviso cuando su pedido sale, con una franja horaria y un link de seguimiento, las consultas "¿dónde está mi pedido?" bajan al menos un 50%, y Alejo sabe en el momento qué se entregó, qué no y qué se cobró.*

### 17.3 Validación previa, sin código (en paralelo con este SRS)

|  |  |  |  |
| :-: | :-: | :-: | :-: |
| Semana | Qué se hace | Quién | Qué se registra |
| 1 — Línea base | Nada cambia | Quien atiende el WhatsApp y el teléfono | Una marca por cada consulta "¿dónde está?/¿a qué hora llega?", por día |
| 2 — Prueba manual | Alejo manda a mano "Tu pedido salió, llega entre X e Y" a los clientes del día (sin link) | Alejo | Consultas por día (igual que la semana 1) y tiempo que le llevó mandar los avisos |

**Regla de decisión:** si en la semana 2 las consultas **no bajan al menos un 30%**, se frenan los avisos al cliente y su página de seguimiento (Sprint 4) y se revisa el problema con Alejo. La importación, el motor de estados y el panel (Sprints 0 a 2) sirven igual para saber qué se entregó y qué se cobró, así que se desarrollan en paralelo con estas dos semanas. Durante la semana 1 no se manda ningún aviso, para no ensuciar la línea base. (El 30% es menor que la meta del MVP porque el aviso manual no tiene link ni "llegando".)

### 17.4 Alcance del MVP

Todos los requisitos **M** de las secciones 12 y 13. Quedan afuera los **W** (sección 18).

### 17.5 Criterios de éxito (fijados antes de medir)

|  |  |  |
| :-: | :-: | :-: |
| \\\# | Indicador | Criterio |
| 1 | Uso real | 4 semanas de reparto (unos 16 días) usando el sistema |
| 2 | Consultas | −50% o más contra la línea base de la semana 1 |
| 3 | Repartidor | ≥ 80% de las entregas de Sergio marcadas por él mismo el mismo día |
| 4 | Exactitud | 0 avisos al cliente equivocado; 0 estados incorrectos sin corregir al cierre del día |
| 5 | Cobros | El resumen coincide con lo que rinde el repartidor el 100% de los días |
| 6 | Utilidad | Alejo quiere seguir usándolo y los dueños deciden mantenerlo (decisión, no opinión) |

### 17.6 Decisión al final

  - **Seguir y mejorar:** se cumplen 5 o 6 criterios, incluidos el 2 y el 6.
  - **Modificar y volver a probar 2 semanas:** se cumplen 3 o 4.
  - **Replantear o descartar:** 2 o menos, o falla el criterio 6.

## 18. Fuera de alcance y evolución futura

|  |  |
| :-: | :-: |
| Ítem | Motivo |
| Otras empresas (multiempresa) | Primero validar en Casa Gourmet (Q1). |
| Integración con Bondarea | No tiene API pública; los términos prohíben la recolección automatizada. Se puede consultar a Bondarea por sus desarrollos a medida. |
| Envío automático por WhatsApp Business API | Costo por conversación; se evalúa si los 25 clics por día molestan. |
| Chatbot | Después del MVP. Antes, revisar el bot de WhatsApp que ya tiene Bondarea. |
| Franja con horas reales por localidad | Necesita datos de varias semanas de entregas reales. |
| Mapa y ubicación GPS del repartidor | No hace falta para la hipótesis. |
| Estadísticas | Después del MVP (los datos ya se guardan). |
| Montos y rendición de caja | Después del MVP. |
| Roles y permisos distintos | Todos los usuarios iguales en el MVP. |
| Armado u optimización del recorrido | Lo hace Alejo en el Excel. |
| Marcar entregados en Bondarea | Sigue siendo manual en Bondarea. |
| Avisos del tablero con la pestaña cerrada o en el celular | Se resuelve con el sonido en la pestaña abierta (RF-11 bis). Si hiciera falta: mensaje agrupado del servidor a la app gratuita ntfy, sin nombres de clientes (opción más simple); Web Push exige instalar la web en iPhone y más mantenimiento. |

## 19. Supuestos, restricciones y dependencias

### 19.1 Supuestos

  - S-01: Alejo sigue armando el Excel en el formato RUTA del 19/11/2026.
  - S-02: Cada solapa tiene un único repartidor y su nombre está en el título.
  - S-03: Todos los pedidos tienen comprobante en el comentario.
  - S-04: Los repartidores tienen un celular con WhatsApp, navegador y datos móviles (aunque a veces sin señal).
  - S-05: El reloj del celular del repartidor está razonablemente en hora (RN-20 cubre los desvíos).
  - S-06: Casa Gourmet tiene un WhatsApp desde el cual se pueden enviar los avisos desde la PC (WhatsApp Web o Desktop).

### 19.2 Restricciones

  - R-01: No acceder a Bondarea de forma automatizada (términos de uso).
  - R-02: Costo ≤ US$ 10 por mes (RNF-35).
  - R-03: Cuentas, código y datos a nombre de Casa Gourmet (OP-03, RNF-27).
  - R-04: Desarrollo en horario de trabajo de Tobias en Casa Gourmet, con acuerdo de los dueños.

### 19.3 Dependencias

  - D-01: Aprobación de este SRS por los dueños (Fede, Añu y Andrés), con la validación de Alejo como usuario principal.
  - D-02: Medición de la línea base y prueba manual (§17.3).
  - D-03: Creación de la organización de GitHub, del workspace de Trello y de las cuentas de hosting a nombre de Casa Gourmet.
  - D-04: Disposición de Sergio para la prueba de usabilidad (RNF-03).

## 20. Decisiones tomadas por defecto (a revisar)

Estos valores **no** se discutieron en la entrevista. Se fijaron para que el documento no sea ambiguo; Tobias y Alejo los confirman o los cambian antes de aprobar la versión 1.0.

|  |  |  |
| :-: | :-: | :-: |
| \\\# | Decisión por defecto | Dónde |
| D1 | **Reprogramar** no calcula "el próximo día de la zona" (Q18), porque la zona **no está en el Excel**. El pedido queda A_REPROGRAMAR y se vincula cuando su comprobante aparece en una hoja futura. | CU-09, RF-30 |
| D2 | Un error en una sola fila rechaza el archivo completo. | RF-06 |
| D3 | Ruta identificada por fecha + nombre del repartidor. | RN-07 |
| D4 | Motivos de no entrega: No responde / Dirección incorrecta / Rechazó / Otro. | CU-14 |
| D5 | Texto del aviso y del mensaje al repartidor. **Aprobado por Alejo el 19/11/2026.** | RN-16, RN-17 |
| D6 | La purga borra también el nombre del cliente (además de teléfono y dirección), y el comentario. | RN-18 |
| D7 | Sesión del panel de 12 horas; bloqueo de 15 minutos tras 5 intentos. | RF-02, RF-03 |
| D8 | El tablero se actualiza cada 30 s; la página del cliente, cada 60 s. | RF-11, RF-25 |
| D9 | Disponibilidad exigida de martes a sábado, de 7:00 a 21:00. | RNF-10 |
| D10 | La página del cliente muestra el comprobante y la localidad. | RN-14 |
| D11 | Una parada que ya se entregó o falló no se quita aunque desaparezca del Excel. | CU-03 FA-1 |
| D12 | Prueba manual: umbral de −30% para seguir adelante. | §17.3 |
| D13 | Se suma una exportación a CSV como **S** (deseable). | RF-36 |

## 21. Matriz de trazabilidad

|  |  |  |  |
| :-: | :-: | :-: | :-: |
| Necesidad | Objetivo | Casos de uso | Requisitos |
| NB-01 Menos consultas | OB-01 | CU-07, CU-08, CU-18 | RF-23–RF-28 |
| NB-02 Visibilidad del reparto | OB-02, OB-03 | CU-04, CU-05, CU-13, CU-14, CU-17 | RF-10–RF-22 |
| NB-03 Entregas fallidas | OB-03 | CU-09, CU-14 | RF-18, RF-29, RF-30 |
| NB-04 Cobranza | OB-04 | CU-11, CU-13 | RF-17, RF-32, RF-33 |
| NB-05 Previsibilidad del cliente | OB-01 | CU-07, CU-18 | RF-23, RF-25, RF-26 |
| NB-06 Herramienta de la empresa | OB-05 | CU-19, CU-20 | RNF-27–RNF-31, RNF-35 |
| NB-07 Poco trabajo para el repartidor | OB-02 | CU-13–CU-17 | RNF-01–RNF-03, RNF-07, RF-20 |

