# Backup nocturno (Railway Hobby -> repo privado de GitHub)

Servicio cron dentro de Railway (06:00 UTC = 03:00 Argentina): pg_dump (Postgres 18), cifrado AES-256 y subida
a un repo PRIVADO de la cuenta de Casa Gourmet. Guarda 7 dias; el historial se pisa cada noche (un solo commit).
Si falla, el servicio queda en rojo en Railway. Nunca se sube un dump sin cifrar (se cifra en la misma tuberia).

## Preparacion (una vez)
1. Cuenta de GitHub de Casa Gourmet (con 2FA). Crear repo PRIVADO `seguimiento-backups`, con un README inicial.
2. Crear un fine-grained token: solo ese repo, permiso Contents: Read and write, vencimiento 1 año (anotar la fecha de renovacion).
3. Frase de cifrado larga, guardada FUERA de Railway (gestor de claves + copia en papel). Sin ella los backups no se abren.
4. Railway: New -> servicio desde el repo `seguimiento-entregas`, carpeta raiz `backup/`. Variables:
   `DATABASE_URL` (URL interna `*.railway.internal`, empezando con `postgresql://`), `BACKUP_PASSPHRASE`, `GH_TOKEN`, `GH_REPO` (cuenta/seguimiento-backups), opcional `RETENTION_DAYS`, `HEALTHCHECK_URL`.

## Restaurar
Bajar el .enc del repo y, con `BACKUP_PASSPHRASE` en el entorno: `restore.sh archivo.dump.enc <URL_base_NUEVA>`.
Probar siempre en una base nueva, nunca encima de produccion.
