# Fixtures

Solo archivos **anonimizados** (nombres, teléfonos, direcciones y comprobantes
inventados), según RNF-28. Es la única carpeta donde git acepta `.xlsx` y `.csv`:
revisar cada archivo antes de commitearlo.

## Cómo se generan

```
python tests/fixtures/generar_fixtures.py
```

El script escribe los `.xlsx` desde cero con datos inventados y **nunca lee las
hojas reales**. De las hojas reales del 18/11 y 19/11/2026 solo se copió la
estructura: título, encabezado, celdas de texto, horas, formas de pago,
restricciones horarias, "reprogramado", paradas sin teléfono y el bloque de QR
del final (acá con rectángulos grises en lugar de los QR, que tenían el recorrido
real). Necesita `openpyxl`; `Pillow` es opcional (sin Pillow no agrega imágenes).

Convenciones de los datos inventados:

- Teléfonos `110000NNNN` (rango no asignado) y uno `2940000024` (otra característica).
- Comprobantes con el formato real (`FB0010-`, `FA0010-`, `NOP0999-`) pero en
  series que no existen (`0000 9xxx`, `0000 8xxx`, `0009 xxxx`).
- Calles con nombres inventados ("Calle Ficticia", "Pasaje Prueba"...); las
  localidades son reales para que tenga sentido la localidad guardada.
- Repartidor "Sergio" y salida "Besares 2063, Virreyes" son datos de la empresa
  que ya figuran en el SRS (§14.1); "Hernán" es inventado.

## Válidos

| Archivo | Qué tiene | Resultado esperado |
| --- | --- | --- |
| `valido_1_solapa_19-11.xlsx` | Copia del 19/11: 1 solapa, Sergio, salida 9:30, 26 paradas. Paradas 8 y 22 sin teléfono; la 24 con característica 294. Reprogramado en 14, 16 y 23. Restricciones horarias en el comentario (1, 3, 4, 6, 11, 12, 14, 18, 25). Bloque de QR abajo. | Importa sin errores. Advertencias: 2 sin teléfono. 24 avisos pendientes (HU-13). |
| `valido_2_solapas_20-11.xlsx` | Hoja 1: Sergio, 5 paradas (una sin teléfono, una "transfiere", una reprogramada). Hoja 2: Hernán, 5 paradas, fecha `dd/mm/aaaa`. Hoja 3 vacía. | 2 rutas. Hoja 3 ignorada (RN-01). Advertencias en Hoja 2: parada 2 sin hora; parada 3 teléfono inválido (`11 5555`); parada 4 teléfono inválido (`15-0000-0204`, sin característica). Válidos tras normalizar: `+54 9 11 0000-0201` y `011 15 0000-0202`. Parada 4: comprobante en el medio del comentario. |

## Inválidos (cada uno tiene un solo defecto, sobre la base del 19/11)

| Archivo | Defecto | Error esperado |
| --- | --- | --- |
| `invalido_sin_columna_telefono.xlsx` | Encabezado sin la columna Teléfono | Solapa 'Hoja 1': falta la columna Teléfono (RN-03) |
| `invalido_sin_titulo.xlsx` | Sin la fila "Ruta dd/mm - ..." | Solapa 'Hoja 1': no se encontró el título (RN-02) |
| `invalido_comprobante_repetido.xlsx` | La parada 12 repite `FB0010-00009002` de la parada 5 | Fila 16: comprobante repetido (RN-05) |
| `invalido_fecha_distinta.xlsx` | La parada 10 dice `20/11/26` | Fila 14: la fecha no coincide con el título (RN-04) |
| `invalido_sin_comprobante.xlsx` | La parada 7 dice solo "abona en efectivo" | Desde la SRS v0.16 se importa completo: la fila 11 se carga con código provisorio y queda una advertencia "sin comprobante" (RN-04/RN-05). Se mantiene el nombre del archivo. |
| `invalido_formato_viejo_18-11.xlsx` | Formato del 18/11: título "Ruta 18/11" sin repartidor ni salida, encabezado en 2 filas, sin Hora aprox., 21 paradas | Rechazo del archivo completo: el título no dice el repartidor (RN-02) y el encabezado no coincide (RN-03) |

Las filas son las de Excel: el encabezado está en la fila 4 y la parada N en la fila 4 + N.
