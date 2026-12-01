#!/bin/sh
set -e

# Antivirus o proxies que inspeccionan HTTPS (p. ej. Kaspersky) firman con su propio certificado.
# Si hay certificados extra en /certs, se suman a los del sistema.
extra=""
for cert in /certs/*.crt /certs/*.pem; do
    [ -f "$cert" ] && extra="$extra $cert"
done
if [ -n "$extra" ]; then
    # shellcheck disable=SC2086  # la lista de archivos se separa a propósito
    cat /etc/ssl/certs/ca-certificates.crt $extra > /tmp/ca-bundle.pem
    export SSL_CERT_FILE=/tmp/ca-bundle.pem PIP_CERT=/tmp/ca-bundle.pem
    echo "Usando certificados extra:$extra"
fi

# Las plataformas cambian seguido; una versión vieja de yt-dlp deja de descargar.
# Si no hay internet al arrancar, se sigue con la versión instalada.
if [ "${AUTO_UPDATE_YTDLP:-1}" = "1" ]; then
    echo "Actualizando yt-dlp..."
    pip install --quiet --upgrade --no-cache-dir "yt-dlp[default]" \
        || echo "No se pudo actualizar yt-dlp; uso la versión instalada."
fi

exec "$@"
