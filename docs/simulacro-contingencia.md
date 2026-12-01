# Simulacro de contingencia (DOC-03)

Se hace con **rutas y datos ficticios**. Participan: quien hace de repartidor, quien hace de Administración y el responsable del sistema
(tres personas distintas, o una sola probando los tres papeles si no hay más gente). Duración estimada: 30 a 45 minutos.

## Preparación
1. Hoja de ruta ficticia (partir de una de las ya usadas en pruebas), con 6 paradas: 4 en efectivo y 2 no.
2. Imprimir la hoja de ruta y el instructivo de una página.
3. Importar la hoja en el panel y generar el link del repartidor (no queda en el repo ni en el chat).

## Parte 1: caída antes de salir (escenario A)
1. Con las rutas aún PROGRAMADAS, "el sitio se cae" (no se usa el panel; se actúa como si no abriera).
2. Administración sigue el instructivo, punto 1, con la hoja impresa solamente.
3. El repartidor anota en la hoja: 3 entregadas (2 con cobro Sí, 1 en efectivo sin cobrar), 2 no entregadas (motivos distintos), 1 sin dato.
4. Administración manda al responsable la foto de la hoja.

## Parte 2: recuperación
1. El responsable sigue la sección 4 de [contingencia-sitio.md](contingencia-sitio.md) sin ayuda.
2. Resultado esperado: estados, motivos y cobros del panel coinciden con la hoja; la parada sin dato queda con "Sin dato".
3. Administración confirma que no hizo falta cargar nada ni avisar a ningún cliente por algo ya entregado.

## Parte 3: caída durante la ruta (escenario B)
1. El repartidor abre el link con señal, marca una entrega y corta los datos del celular.
2. Marca dos más sin señal; vuelve la señal y se sincronizan.
3. Mientras estuvo sin señal, el panel corrige una de esas paradas a otro estado (provoca un conflicto).
4. El responsable lo encuentra en `/alertas` y lo marca como revisado.

## Qué anotar
- Qué punto trabó y qué palabra no se entendió (de la hoja o de la guía).
- Cuánto tardó la recuperación (Parte 2).
- Si algún paso del panel mencionado en la guía no existe con ese nombre o no funciona como dice. Se corrige el documento.

Si todo salió bien, el plan B está probado. Los ejemplos de este simulacro no deben incluir datos reales de clientes.
