# Modelo de estados (SRS §10)

## Parada

```mermaid
stateDiagram-v2
    [*] --> PROGRAMADA: Importación
    PROGRAMADA --> EN_CAMINO: "Salió" (CU-05)
    EN_CAMINO --> LLEGANDO: RN-12
    LLEGANDO --> EN_CAMINO: RN-12 eligió otra parada
    EN_CAMINO --> ENTREGADA: CU-13 / CU-12 / CU-10
    LLEGANDO --> ENTREGADA: CU-13 / CU-12 / CU-10
    EN_CAMINO --> NO_ENTREGADA: motivo obligatorio
    LLEGANDO --> NO_ENTREGADA: motivo obligatorio
    ENTREGADA --> EN_CAMINO: deshacer ≤ 2 min (CU-15) / panel (CU-10)
    NO_ENTREGADA --> EN_CAMINO: deshacer ≤ 2 min (CU-15) / panel (CU-10)
    ENTREGADA --> NO_ENTREGADA: panel, CU-10 con motivo
    NO_ENTREGADA --> ENTREGADA: panel, CU-10 con motivo
    PROGRAMADA --> QUITADA: reimportación (CU-03)
    EN_CAMINO --> QUITADA: reimportación (CU-03)
    LLEGANDO --> QUITADA: reimportación (CU-03)
    QUITADA --> PROGRAMADA: reaparece en reimportación del día
    QUITADA --> EN_CAMINO: reaparece en reimportación del día
```

Cualquier otra transición la rechaza el servidor. El estado sale del último evento válido (§10.3).

## Ruta

```mermaid
stateDiagram-v2
    [*] --> PROGRAMADA
    PROGRAMADA --> EN_CAMINO: salió
    EN_CAMINO --> CERRADA: no quedan paradas EN_CAMINO ni LLEGANDO
```

## Resolución del pedido (solo después de NO_ENTREGADA)

```mermaid
stateDiagram-v2
    [*] --> NINGUNA
    NINGUNA --> A_REPROGRAMAR
    NINGUNA --> DEVUELTO
```
