#!/usr/bin/env bash
# Installs or updates Türkiye Data Gateway on a Linux server, in one command:
#
#   sudo ./deploy/install.sh --domain gateway.example.edu.tr --email you@example.com
#   sudo ./deploy/install.sh --ip 203.0.113.7          # no domain: certificate for the IP
#   sudo ./deploy/install.sh --tls selfsigned          # no Let's Encrypt at all
#
# Steps: checks the server, installs Docker if missing, writes .env with generated
# secrets (first run only), builds and starts the stack, gets a certificate, loads a
# year of exchange rates (first run only), schedules backups and checks the result.
# Running it again updates a running installation: it backs up the database first and
# keeps .env's secrets. See docs/DEPLOY.md.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DOMAIN=""
IP=""
EMAIL=""
TLS=""
BACKFILL_DAYS=365
SKIP_BACKFILL=0
ASSUME_YES=0

usage() {
    sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
    cat <<'EOF'

Options:
  --domain NAME        domain pointing at this server (Let's Encrypt certificate)
  --ip ADDRESS         public IP address, when there is no domain (Let's Encrypt IP certificate)
  --email ADDRESS      contact for Let's Encrypt expiry notices (optional)
  --tls MODE           letsencrypt (default), selfsigned or off
  --backfill-days N    days of exchange rates to load on the first run (default 365)
  --skip-backfill      do not load historical exchange rates
  --yes                do not stop at warnings
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --domain) DOMAIN="$2"; shift 2 ;;
        --ip) IP="$2"; shift 2 ;;
        --email) EMAIL="$2"; shift 2 ;;
        --tls) TLS="$2"; shift 2 ;;
        --backfill-days) BACKFILL_DAYS="$2"; shift 2 ;;
        --skip-backfill) SKIP_BACKFILL=1; shift ;;
        --yes) ASSUME_YES=1; shift ;;
        -h | --help) usage; exit 0 ;;
        *) echo "unknown option: $1" >&2; usage; exit 2 ;;
    esac
done

# --- output -------------------------------------------------------------------------

if [ -t 1 ]; then B=$'\e[1m' G=$'\e[32m' Y=$'\e[33m' R=$'\e[31m' N=$'\e[0m'; else B="" G="" Y="" R="" N=""; fi
step() { echo; echo "${B}==> $*${N}"; }
ok() { echo "  ${G}ok${N}    $*"; }
warn() { echo "  ${Y}warn${N}  $*"; WARNINGS=$((WARNINGS + 1)); }
fail() { echo "  ${R}fail${N}  $*" >&2; exit 1; }
WARNINGS=0

confirm_warnings() {
    [ "$WARNINGS" -eq 0 ] || [ "$ASSUME_YES" -eq 1 ] && return
    [ -t 0 ] || fail "$WARNINGS warning(s); rerun with --yes to continue anyway"
    read -r -p "  $WARNINGS warning(s) above. Continue? [y/N] " answer
    [ "$answer" = y ] || [ "$answer" = Y ] || exit 1
}

# --- settings -----------------------------------------------------------------------

is_private_ip() {
    case "$1" in
        10.* | 127.* | 192.168.* | 169.254.* | 172.1[6-9].* | 172.2[0-9].* | 172.3[01].* | 100.6[4-9].* | 100.[7-9][0-9].* | 100.1[01][0-9].* | 100.12[0-7].*) return 0 ;;
        *) return 1 ;;
    esac
}

local_ip() {
    ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") print $(i + 1)}' || true
}

# Prints a value from .env, or nothing; never fails (the first run has no .env yet).
env_get() { if [ -f .env ]; then sed -n "s/^$1=//p" .env | tail -n 1; fi; }

env_set() {
    if grep -q "^$1=" .env; then
        sed -i "s|^$1=.*|$1=$2|" .env
    else
        echo "$1=$2" >> .env
    fi
}

secret() { head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# --- 1. server checks ---------------------------------------------------------------

step "Checking the server"

[ "$(id -u)" -eq 0 ] || fail "run as root: sudo $0 $*"

# shellcheck source=/dev/null
. /etc/os-release
ok "$PRETTY_NAME, $(uname -m), kernel $(uname -r)"
case "$(uname -m)" in
    x86_64 | aarch64) ;;
    *) fail "unsupported CPU architecture $(uname -m) (x86_64 or aarch64 needed)" ;;
esac

CPUS=$(nproc)
MEM_MB=$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)
SWAP_MB=$(awk '/SwapTotal/ {print int($2 / 1024)}' /proc/meminfo)
ok "$CPUS CPU, $MEM_MB MB memory, $SWAP_MB MB swap"
if [ "$MEM_MB" -lt 1800 ] && [ "$SWAP_MB" -lt 1024 ]; then
    # Building the web app needs about 1 GB on top of the running services.
    if [ ! -f /swapfile ]; then
        fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap -q /swapfile && swapon /swapfile
        echo "/swapfile none swap sw 0 0" >> /etc/fstab
        ok "added a 2 GB swap file (/swapfile): under 2 GB of memory"
    fi
fi
[ "$MEM_MB" -ge 900 ] || warn "under 1 GB of memory; the stack needs about 1 GB"

DISK_GB=$(df -Pk "$ROOT" | awk 'NR == 2 {print int($4 / 1024 / 1024)}')
if [ "$DISK_GB" -lt 5 ]; then
    fail "only $DISK_GB GB free; images, database and backups need at least 5 GB"
elif [ "$DISK_GB" -lt 10 ]; then
    warn "$DISK_GB GB free; 10 GB or more is recommended"
else
    ok "$DISK_GB GB free disk"
fi

command -v ss >/dev/null || { apt-get update -qq && apt-get install -y -qq iproute2 >/dev/null; }
for port in 80 443; do
    holder=$(ss -ltnpH "sport = :$port" 2>/dev/null | grep -o 'users:(("[^"]*"' | head -n 1 | cut -d'"' -f2 || true)
    if [ -z "$holder" ] || [ "$holder" = docker-proxy ]; then
        ok "port $port free${holder:+ (held by this stack)}"
    else
        fail "port $port is used by '$holder'; stop it first (e.g. systemctl disable --now $holder)"
    fi
done

if command -v timedatectl >/dev/null && [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" != yes ]; then
    warn "the clock is not NTP-synchronised; certificates and timestamps depend on it"
fi

reachable() { curl -sS -o /dev/null --max-time 15 "$1" 2>/dev/null; }
command -v curl >/dev/null || { apt-get update -qq && apt-get install -y -qq curl >/dev/null; }
for url in https://registry-1.docker.io/v2/ https://registry.npmjs.org/ https://pypi.org/simple/; do
    reachable "$url" || fail "cannot reach $url; the build needs it (proxy or firewall?)"
done
ok "package registries reachable"
for url in https://servisnet.afad.gov.tr/ https://www.tcmb.gov.tr/kurlar/today.xml https://api.ibb.gov.tr/; do
    if reachable "$url"; then ok "source reachable: $url"; else warn "source not reachable: $url (that data will not update)"; fi
done

# --- 2. what to serve ---------------------------------------------------------------

step "Choosing the address and TLS"

TLS="${TLS:-$(env_get TLS_MODE)}"
TLS="${TLS:-letsencrypt}"
case "$TLS" in letsencrypt | selfsigned | off) ;; *) fail "--tls must be letsencrypt, selfsigned or off" ;; esac

NAME="${DOMAIN:-$IP}"
NAME="${NAME:-$(env_get SERVER_NAME)}"
if [ -z "$NAME" ]; then
    NAME=$(local_ip)
    [ -n "$NAME" ] || fail "could not find this server's address; pass --domain or --ip"
    ok "no --domain or --ip given; using this server's address $NAME"
fi

if [ "$TLS" = letsencrypt ]; then
    if [[ "$NAME" =~ ^[0-9.]+$ ]]; then
        if is_private_ip "$NAME"; then
            warn "$NAME is a private address: Let's Encrypt cannot reach it; using a self-signed certificate"
            TLS=selfsigned
        fi
    else
        # getent exits non-zero for an unknown name; that is the warning below, not an error.
        resolved=$(getent ahostsv4 "$NAME" | awk 'NR == 1 {print $1}' || true)
        if [ -z "$resolved" ]; then
            warn "$NAME does not resolve; Let's Encrypt will fail until DNS points it here"
        elif [ -n "$(local_ip)" ] && ! is_private_ip "$(local_ip)" && [ "$resolved" != "$(local_ip)" ]; then
            warn "$NAME resolves to $resolved, but this server is $(local_ip)"
        else
            ok "$NAME resolves to $resolved"
        fi
    fi
fi
ok "serving $NAME with TLS mode '$TLS'"

confirm_warnings

# --- 3. Docker ----------------------------------------------------------------------

step "Docker"

if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
    case "$ID" in
        ubuntu | debian) ;;
        *) fail "install Docker Engine with the compose plugin for $PRETTY_NAME, then rerun: https://docs.docker.com/engine/install/" ;;
    esac
    # Docker's own apt repository (https://docs.docker.com/engine/install/ubuntu/).
    apt-get update -qq
    apt-get install -y -qq ca-certificates curl git >/dev/null
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID ${VERSION_CODENAME:-} stable" \
        > /etc/apt/sources.list.d/docker.list
    apt-get update -qq
    apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin >/dev/null
fi
systemctl enable --now docker >/dev/null 2>&1 || true
docker info >/dev/null 2>&1 || fail "Docker is installed but its daemon is not running (systemctl status docker)"
ok "$(docker --version), compose $(docker compose version --short)"

# --- 4. configuration ---------------------------------------------------------------

step "Configuration (.env)"

FIRST_RUN=0
if [ ! -f .env ]; then
    FIRST_RUN=1
    db_password=$(secret)
    redis_password=$(secret)
    cat > .env <<EOF
# Written by deploy/install.sh on $(date -u +%F). Keep it private; it is never committed.
POSTGRES_DB=gateway
POSTGRES_USER=gateway
POSTGRES_PASSWORD=$db_password

REDIS_PASSWORD=$redis_password

DATABASE_URL=postgresql+psycopg://gateway:$db_password@db:5432/gateway
REDIS_URL=redis://:$redis_password@redis:6379/0

ENVIRONMENT=production
EOF
    ok "new .env with generated passwords"
else
    ok "keeping the existing .env and its passwords"
fi
# The restricted role the API and the workers connect as (backend/app/db_roles.py);
# added to an older .env on update.
if [ -z "$(env_get APP_DB_PASSWORD)" ]; then
    env_set APP_DB_USER gateway_app
    env_set APP_DB_PASSWORD "$(secret)"
    ok "generated a password for the application's database role"
fi
chmod 600 .env

# One API process per core, as long as memory allows about 400 MB for each (the
# database, Redis and the Celery worker need the rest), and at most 8.
WORKERS=$((CPUS < MEM_MB / 400 ? CPUS : MEM_MB / 400))
WORKERS=$((WORKERS < 1 ? 1 : WORKERS > 8 ? 8 : WORKERS))
env_set COMPOSE_FILE docker-compose.yml:docker-compose.prod.yml
env_set HTTP_PORT 80
env_set API_WORKERS "$WORKERS"
env_set SERVER_NAME "$NAME"
env_set TLS_MODE "$TLS"
ok "SERVER_NAME=$NAME TLS_MODE=$TLS API_WORKERS=$WORKERS"

if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
    ufw allow 80/tcp >/dev/null && ufw allow 443/tcp >/dev/null
    ok "firewall (ufw): ports 80 and 443 allowed"
fi

# --- 5. build and start -------------------------------------------------------------

if [ "$FIRST_RUN" -eq 0 ] && [ -n "$(docker compose ps -q db 2>/dev/null)" ]; then
    step "Backing up the database before the update"
    "$ROOT/deploy/backup.sh"
fi

step "Building the images (a few minutes on the first run)"
docker compose build --pull --quiet
ok "images built"

step "Starting the services"
docker compose up -d --remove-orphans

migrate_exit=""
for _ in $(seq 60); do
    migrate_exit=$(docker inspect -f '{{.State.Status}}:{{.State.ExitCode}}' "$(docker compose ps -aq migrate)" 2>/dev/null || true)
    case "$migrate_exit" in exited:*) break ;; esac
    sleep 2
done
[ "$migrate_exit" = "exited:0" ] || { docker compose logs --tail 50 migrate; fail "database migration failed ($migrate_exit)"; }
ok "database migrated"

if [ "$TLS" = off ]; then BASE="http://127.0.0.1"; else BASE="https://127.0.0.1"; fi
probe() { curl -fsSk -o /dev/null --max-time 5 -H "Host: $NAME" "$BASE$1"; }
for i in $(seq 60); do
    probe /health/ready && break
    [ "$i" -lt 60 ] || { docker compose ps; docker compose logs --tail 30 api nginx; fail "the API did not become ready"; }
    sleep 3
done
ok "API ready behind nginx"

# --- 6. certificate -----------------------------------------------------------------

# certbot writes the private key readable by root only; nginx runs as uid/gid 101. Give
# that group read access to the certificate files, and nothing else. Run after every
# issuance and renewal (certbot stores the deploy hook with the certificate).
KEY_ACCESS="chgrp -R 101 /etc/letsencrypt/live /etc/letsencrypt/archive && chmod -R g+rX,o-rwx /etc/letsencrypt/live /etc/letsencrypt/archive"

if [ "$TLS" = letsencrypt ]; then
    step "Let's Encrypt certificate"
    if docker compose run --rm --no-deps --entrypoint test certbot -f /etc/letsencrypt/live/gateway/fullchain.pem; then
        # Also covers certificates issued before nginx stopped running as root. nginx has
        # just started and may have fallen back to the self-signed certificate if it
        # could not read the key yet, so restart it once the key is readable.
        docker compose run --rm --no-deps --entrypoint sh certbot -c "$KEY_ACCESS"
        docker compose restart nginx >/dev/null
        ok "certificate already present; certbot renews it"
    else
        if [[ "$NAME" =~ ^[0-9.]+$ ]]; then
            # IP address certificates are short-lived (about 6 days); certbot renews them in time.
            identifier=(--ip-address "$NAME" --preferred-profile shortlived)
        else
            identifier=(-d "$NAME")
        fi
        if [ -n "$EMAIL" ]; then contact=(--email "$EMAIL"); else contact=(--register-unsafely-without-email); fi
        echo "  requesting a certificate for $NAME (this accepts the Let's Encrypt Subscriber Agreement)"
        if docker compose run --rm --no-deps --entrypoint certbot certbot certonly \
            --webroot -w /var/www/acme --cert-name gateway "${identifier[@]}" "${contact[@]}" \
            --deploy-hook "$KEY_ACCESS" --agree-tos --non-interactive --quiet; then
            docker compose restart nginx >/dev/null
            sleep 3
            ok "certificate issued; nginx switched to it"
        else
            warn "no certificate yet: HTTPS runs on a temporary self-signed one. Check that ports 80/443 are open from the internet, then rerun this script"
        fi
    fi
fi

# --- 7. historical data -------------------------------------------------------------

if [ "$FIRST_RUN" -eq 1 ] && [ "$SKIP_BACKFILL" -eq 0 ]; then
    step "Loading $BACKFILL_DAYS days of exchange rates (a few minutes)"
    if docker compose exec -T worker python -m app.ingest.backfill tcmb --days "$BACKFILL_DAYS"; then
        ok "exchange rate history loaded"
    else
        warn "backfill failed; rerun: docker compose exec worker python -m app.ingest.backfill tcmb --days $BACKFILL_DAYS"
    fi
fi

# --- 8. backups ---------------------------------------------------------------------

step "Daily backups"
# Minimal server images may come without cron; a schedule nothing reads is no backup.
if ! command -v cron >/dev/null && ! command -v crond >/dev/null; then
    case "$ID" in
        ubuntu | debian) apt-get update -qq && apt-get install -y -qq cron >/dev/null ;;
        *) warn "cron is not installed; install it, or backups will never run" ;;
    esac
fi
systemctl enable --now cron >/dev/null 2>&1 || systemctl enable --now crond >/dev/null 2>&1 || true
cat > /etc/cron.d/turkiye-data-gateway <<EOF
# Written by deploy/install.sh: database backup every night at 03:30.
30 3 * * * root $ROOT/deploy/backup.sh >> /var/log/turkiye-data-gateway-backup.log 2>&1
EOF
chmod 644 /etc/cron.d/turkiye-data-gateway
if systemctl is-active --quiet cron 2>/dev/null || systemctl is-active --quiet crond 2>/dev/null; then
    ok "03:30 every night into $ROOT/backups (last 14 kept); cron is running"
else
    warn "cron is not running, so the nightly backup will not run: systemctl enable --now cron"
fi
# Prove now that a backup works, rather than at 03:30 when no one is watching.
if "$ROOT/deploy/backup.sh" >/dev/null; then
    # shellcheck disable=SC2012  # our own timestamped names, without spaces
    ok "a test backup succeeded: $(ls -1t "$ROOT"/backups/gateway-*.dump | head -n 1)"
else
    warn "the test backup failed; run deploy/backup.sh to see why"
fi

# --- 9. checks ----------------------------------------------------------------------

step "Checking the result"
"$ROOT/deploy/smoke.sh" || warn "some checks failed; see above"

if [ "$TLS" = off ]; then URL="http://$NAME"; else URL="https://$NAME"; fi
echo
echo "${B}Done.${N} $URL  (API reference: $URL/docs)"
[ "$TLS" = selfsigned ] && echo "The certificate is self-signed: browsers show a warning before the first visit."
echo "Status: docker compose ps    Logs: docker compose logs -f api worker"
[ "$WARNINGS" -eq 0 ] || echo "${Y}$WARNINGS warning(s) above.${N}"
