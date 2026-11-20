# Componentes y capas (SRS §15, RNF-31)

```mermaid
flowchart TB
    subgraph Clientes
        Panel["Panel web (PC)"]
        PWA["App del repartidor (PWA)<br/>Service Worker + cola offline"]
        Seg["Página de seguimiento (cliente)"]
    end

    subgraph api["seguimiento.api (FastAPI)"]
        HTTP["API HTTP: valida y delega<br/>/api/panel · /api/repartidor/{token} · /api/seguimiento/{token}"]
    end

    subgraph dominio["seguimiento.dominio (sin web ni base)"]
        Imp["Importador de hojas de ruta"]
        Com["Intérprete de Comentario"]
        Est["Motor de estados"]
        Fra["Cálculo de franja"]
        Avi["Generador de avisos"]
        Cob["Cobranzas"]
    end

    subgraph infra["seguimiento.infra"]
        Repo["Repositorios / SQLAlchemy"]
        Tareas["Tareas programadas (purga, vencimientos)"]
    end

    PG[("PostgreSQL")]

    Panel --> HTTP
    PWA --> HTTP
    Seg --> HTTP
    HTTP --> dominio
    HTTP --> infra
    infra --> PG
    Tareas --> PG
```

Regla: las flechas van hacia el dominio, nunca desde el dominio hacia `api` o `infra`.
`tests/dominio/test_independencia.py` lo verifica en cada push.
