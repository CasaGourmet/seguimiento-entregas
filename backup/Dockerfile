FROM postgres:18-alpine
RUN apk add --no-cache openssl git curl
COPY backup.sh restore.sh verify.sh retencion.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/backup.sh /usr/local/bin/restore.sh /usr/local/bin/verify.sh /usr/local/bin/retencion.sh
CMD ["/usr/local/bin/backup.sh"]
