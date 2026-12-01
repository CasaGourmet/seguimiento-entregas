# Backup nocturno (Railway Hobby -> repo privado de GitHub)

Servicio cron dentro de Railway (06:00 UTC = 03:00 Argentina): pg_dump (Postgres 18), cifrado AES-256 y subida
a un repo PRIVADO de la cuenta de Casa Gourmet. Guarda las 7 copias mas nuevas (una por noche); el historial se pisa cada noche (un solo commit).
Si falla, el servicio queda en rojo en Railway. Nunca se sube un dump sin cifrar (se cifra en la misma tuberia).

## Preparacion (una vez)
1. Cuenta de GitHub de Casa Gourmet (con 2FA). Crear repo PRIVADO `seguimiento-backups`, con un README inicial.
2. Crear un fine-grained token: solo ese repo, permiso Contents: Read and write, vencimiento 1 año (anotar la fecha de renovacion).
3. Frase de cifrado larga, guardada FUERA de Railway (gestor de claves + copia en papel). Sin ella los backups no se abren.
4. Railway: New -> servicio desde el repo `seguimiento-entregas`, carpeta raiz `backup/`. Variables:
   `DATABASE_URL` (URL interna `*.railway.internal`, empezando con `postgresql://`), `BACKUP_PASSPHRASE`, `GH_TOKEN`, `GH_REPO` (cuenta/seguimiento-backups), opcional `RETENTION_COPIES` (default 7), `HEALTHCHECK_URL` (ver "Aviso si falla").

## Retencion de 7 dias
`retencion.sh` conserva las 7 copias mas nuevas y borra el resto, mirando la fecha que lleva el nombre del archivo
(`seguimiento-AAAAMMDDTHHMMSSZ.dump.enc`). No usa la fecha del archivo porque al clonar el repo todos quedan con la de hoy.

## Aviso si falla (healthchecks.io, gratis)
1. Crear un chequeo en healthchecks.io: periodo 1 dia, margen (grace) 2 horas, aviso por mail a la casilla de Casa Gourmet.
2. Copiar su URL de ping a la variable `HEALTHCHECK_URL` del servicio de backup en Railway (la URL es un secreto: no va en archivos ni en chats).
3. El script avisa de dos formas: si termina bien manda el ping de exito; si falla en cualquier paso manda `/fail` y el mail sale al instante.
   Si el servicio ni siquiera arranca, el ping de exito no llega y el mail sale cuando vence el margen.

## Restaurar paso a paso (siempre en una base NUEVA)
Necesitas: la frase de cifrado (`BACKUP_PASSPHRASE`), acceso al repo `seguimiento-backups` y un cliente de Postgres 18.
Lo mas simple es hacerlo desde el servicio de backup en Railway (ya trae `psql`, `pg_restore` y `openssl`).

1. Bajar del repo `seguimiento-backups` el `.dump.enc` mas reciente (o el del dia que se necesite).
2. Crear la base nueva: `psql "$DATABASE_URL" -c "CREATE DATABASE restaurada_prueba"`.
3. Restaurar: `restore.sh seguimiento-AAAAMMDDTHHMMSSZ.dump.enc "${DATABASE_URL%/*}/restaurada_prueba"` (con `BACKUP_PASSPHRASE` en el entorno).
4. Verificar: `psql "${DATABASE_URL%/*}/restaurada_prueba" -c "\dt"` debe listar las tablas, y los conteos
   (`select count(*) from paradas;`, `rutas`, `eventos`) deben coincidir con la base real.
5. Para usar la copia de verdad: apuntar la `DATABASE_URL` de la app a la base restaurada (o restaurar a la base definitiva
   solo si la original esta perdida) y arrancar. Cuando se termine de probar: `psql "$DATABASE_URL" -c "DROP DATABASE restaurada_prueba"`.

`verify.sh` hace los pasos 2 a 4 solo, con la copia mas reciente, en una base temporal que despues borra.
Nunca restaurar encima de la base de produccion.

## Monitor de disponibilidad (UptimeRobot, gratis)
1. Cuenta gratuita en uptimerobot.com, monitor tipo HTTP(s) a `https://<dominio de la app>/health`, intervalo de 5 minutos.
2. Contacto de alerta: mail de Casa Gourmet. Avisa cuando cae y cuando vuelve.
3. El plan gratis no permite limitar el horario: los avisos llegan tambien fuera de martes a sabado 7:00-21:00.
   La disponibilidad del periodo (objetivo 99 %, RNF-10) se lee en el panel del monitor; el grafico de tiempo de respuesta
   muestra si alguna peticion supera los 3 segundos (RNF-11).
