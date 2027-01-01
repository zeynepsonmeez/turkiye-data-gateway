#!/bin/sh
# Picks the server blocks and the certificate before nginx starts (the official image
# runs /docker-entrypoint.d/*.sh first), then keeps watching for a new certificate.
#
# TLS_MODE
#   off          HTTP only (the default; local development)
#   letsencrypt  HTTPS with the Let's Encrypt certificate in /etc/letsencrypt/live/gateway.
#                Until certbot has issued it, a self-signed one stands in, so nginx can
#                start and answer the challenge that issues the real one.
#   selfsigned   HTTPS with a self-signed certificate (no domain, no Let's Encrypt)
# SERVER_NAME    the domain or IP address this server answers for (and the self-signed
#                certificate is made for). Other Host headers get no answer. Unset: any.
set -eu

MODE="${TLS_MODE:-off}"
NAME="${SERVER_NAME:-localhost}"
LIVE=/etc/letsencrypt/live/gateway
FALLBACK=/etc/nginx/tls-selfsigned
HSTS='add_header Strict-Transport-Security "max-age=31536000" always;'

log() { echo "40-site.sh: $*" >&2; }

# Hosts served: SERVER_NAME, plus the names used on the server itself and between
# containers (health checks, scanners).
if [ -n "${SERVER_NAME:-}" ]; then
    case "$SERVER_NAME" in
        *[!A-Za-z0-9.:-]*) log "SERVER_NAME '$SERVER_NAME' is not a host name or address"; exit 1 ;;
    esac
    printf 'default 1;\n%s 0;\nlocalhost 0;\n127.0.0.1 0;\nnginx 0;\n' "$SERVER_NAME" \
        > /etc/nginx/runtime/hosts.map
    log "answering for $SERVER_NAME only"
else
    echo "default 0;" > /etc/nginx/runtime/hosts.map
fi

self_signed() {
    [ -f "$FALLBACK/fullchain.pem" ] && return
    mkdir -p "$FALLBACK"
    case "$NAME" in
        *[!0-9.]*) san="DNS:$NAME" ;;
        *) san="IP:$NAME" ;;
    esac
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
        -days 30 -subj "/CN=$NAME" -addext "subjectAltName=$san" \
        -keyout "$FALLBACK/privkey.pem" -out "$FALLBACK/fullchain.pem" 2>/dev/null
    log "made a self-signed certificate for $NAME"
}

# Prints which certificate is in use; the watcher compares it to spot a change.
select_certificate() {
    if [ "$MODE" = letsencrypt ] && [ -f "$LIVE/fullchain.pem" ]; then
        dir=$LIVE
        echo "$HSTS" > /etc/nginx/runtime/hsts.conf
    else
        self_signed
        dir=$FALLBACK
        : > /etc/nginx/runtime/hsts.conf
    fi
    mkdir -p /etc/nginx/tls
    ln -sf "$dir/fullchain.pem" /etc/nginx/tls/fullchain.pem
    ln -sf "$dir/privkey.pem" /etc/nginx/tls/privkey.pem
    # The live files are links to the newest files in archive/; a renewal changes them.
    readlink -f "$dir/fullchain.pem"
}

case "$MODE" in
    off)
        cp /etc/nginx/sites/http.conf /etc/nginx/site/active.conf
        : > /etc/nginx/runtime/hsts.conf
        log "HTTP only"
        exit 0
        ;;
    letsencrypt | selfsigned)
        cp /etc/nginx/sites/https.conf /etc/nginx/site/active.conf
        current=$(select_certificate)
        log "HTTPS with $current"
        ;;
    *)
        log "unknown TLS_MODE '$MODE' (expected off, letsencrypt or selfsigned)"
        exit 1
        ;;
esac

[ "$MODE" = letsencrypt ] || exit 0

# Reload nginx when certbot issues or renews the certificate. Checking a link every
# few minutes is cheap and needs no access to the Docker socket from the certbot container.
(
    while sleep 300; do
        latest=$(select_certificate)
        if [ "$latest" != "$current" ] && nginx -t -q; then
            nginx -s reload
            log "certificate changed, reloaded: $latest"
            current=$latest
        fi
    done
) &
