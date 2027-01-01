#!/usr/bin/env bash
# Checks a running installation from the outside, the way a visitor sees it.
#
#   ./deploy/smoke.sh                       # on the server: uses SERVER_NAME and TLS_MODE from .env
#   ./deploy/smoke.sh https://gateway.example.edu.tr   # from anywhere
#
# Exits non-zero if any check fails.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
env_get() { if [ -f "$ROOT/.env" ]; then sed -n "s/^$1=//p" "$ROOT/.env" | tail -n 1; fi; }

CURL=(curl -sS --max-time 15)
if [ $# -ge 1 ]; then
    URL="${1%/}"
    TLS_MODE=$([[ "$URL" == https://* ]] && echo letsencrypt || echo off)
    [ "${2:-}" = --insecure ] && { CURL+=(-k); TLS_MODE=selfsigned; }
else
    NAME=$(env_get SERVER_NAME)
    TLS_MODE=$(env_get TLS_MODE)
    NAME="${NAME:-localhost}"
    TLS_MODE="${TLS_MODE:-off}"
    if [ "$TLS_MODE" = off ]; then
        URL="http://$NAME"
        CURL+=(--resolve "$NAME:80:127.0.0.1")
    else
        URL="https://$NAME"
        CURL+=(--resolve "$NAME:443:127.0.0.1" --resolve "$NAME:80:127.0.0.1")
        [ "$TLS_MODE" = selfsigned ] && CURL+=(-k)
    fi
fi

if [ -t 1 ]; then G=$'\e[32m' R=$'\e[31m' N=$'\e[0m'; else G="" R="" N=""; fi
FAILED=0
pass() { echo "  ${G}pass${N}  $*"; }
flunk() { echo "  ${R}FAIL${N}  $*"; FAILED=$((FAILED + 1)); }

# check NAME PATH EXPECTED_STATUS [HEADER_REGEX...]
check() {
    local name=$1 path=$2 expected=$3
    shift 3
    local out status
    if ! out=$("${CURL[@]}" -o /dev/null -D - "$URL$path" 2>&1); then
        flunk "$name: $(echo "$out" | tail -n 1)"
        return
    fi
    status=$(echo "$out" | awk 'toupper($1) ~ /^HTTP/ {code = $2} END {print code}')
    if [ "$status" != "$expected" ]; then
        flunk "$name: HTTP $status, expected $expected"
        return
    fi
    for pattern in "$@"; do
        if ! echo "$out" | tr -d '\r' | grep -qiE "$pattern"; then
            flunk "$name: no header matching '$pattern'"
            return
        fi
    done
    pass "$name"
}

echo "Checking $URL"

check "liveness" /health/live 200
check "readiness (database and Redis)" /health/ready 200
check "web app" / 200 "^content-security-policy: default-src 'self'" "^x-content-type-options: nosniff" "^x-frame-options: DENY" "^cross-origin-opener-policy: same-origin" "^cross-origin-resource-policy: same-origin"
check "client routes fall back to the app" /quakes 200
check "API reference" /docs 200
check "data sources (live status, not cached)" /v1/meta/sources 200 "^content-type: application/json"
check "earthquakes (cached)" "/v1/quakes?limit=1" 200 "^etag:" "^cache-control: public"
check "exchange rates" /v1/fx/rates 200
check "air quality stations" /v1/air/stations 200
check "unknown resource is a problem+json 404" /v1/quakes/999999999999 404 "^content-type: application/problem\+json"
check "account needs a session" /v1/me 401 "^content-type: application/problem\+json"
check "no server version" / 200 "^server: nginx\s*$"

# Anonymous answers can come from the shared micro-cache, so they must not carry one
# client's RateLimit-* headers to the next (S-10).
if "${CURL[@]}" -o /dev/null -D - "$URL/v1/quakes?limit=1" 2>/dev/null | tr -d '\r' \
    | grep -qi '^ratelimit-remaining:'; then
    flunk "an anonymous, cacheable answer carries RateLimit-Remaining"
else
    pass "anonymous, cacheable answers carry no per-client rate limit headers"
fi

# A client must not choose the address it is rate-limited as (S-02): two requests with
# different forged X-Forwarded-For headers must draw on the same counter.
remaining() {
    "${CURL[@]}" -o /dev/null -D - -H "X-Forwarded-For: $1" "$URL/v1/me" 2>/dev/null \
        | tr -d '\r' | sed -n 's/^ratelimit-remaining: *//Ip' | head -n 1
}
first=$(remaining 203.0.113.1)
second=$(remaining 198.51.100.2)
if [ -n "$first" ] && [ -n "$second" ] && [ "$second" -lt "$first" ]; then
    pass "a forged X-Forwarded-For does not change the client's rate limit"
else
    flunk "a forged X-Forwarded-For got its own rate limit (remaining $first, then $second)"
fi

# On the server itself: ingestion runs in the worker and the scheduler. If either is down,
# every page still answers, but the data silently goes stale.
if [ $# -eq 0 ] && command -v docker >/dev/null; then
    running=$(cd "$ROOT" && docker compose ps --status running --services 2>/dev/null || true)
    for service in worker beat; do
        if grep -qx "$service" <<< "$running"; then
            pass "$service is running (ingestion)"
        else
            flunk "$service is not running, so the data goes stale: docker compose up -d $service"
        fi
    done
fi

if [ -n "$(env_get SERVER_NAME)" ] || [ $# -ge 1 ]; then
    if "${CURL[@]}" -o /dev/null -H "Host: unknown.invalid" "$URL/" 2>/dev/null; then
        flunk "a request for an unknown host is answered"
    else
        pass "a request for an unknown host gets no answer"
    fi
fi

if [[ "$URL" == https://* ]]; then
    http_url="http://${URL#https://}"
    location=$("${CURL[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "$http_url/quakes" 2>/dev/null || true)
    if [[ "$location" == "301 https://"* ]]; then pass "HTTP redirects to HTTPS"; else flunk "HTTP redirects to HTTPS: got '$location'"; fi

    if [ "$TLS_MODE" = letsencrypt ]; then
        check "trusted certificate and HSTS" / 200 "^strict-transport-security: max-age=[0-9]+"
    fi
    if command -v openssl >/dev/null; then
        host=${URL#https://}
        host=${host%%/*}
        target="$host:443"
        [ $# -ge 1 ] || target="127.0.0.1:443"
        # SECLEVEL=0 so that it is the server, not the local OpenSSL, that says no.
        if echo | timeout 10 openssl s_client -connect "$target" -servername "$host" \
            -tls1_1 -cipher 'DEFAULT:@SECLEVEL=0' >/dev/null 2>&1; then
            flunk "TLS 1.1 is accepted"
        else
            pass "TLS 1.1 refused"
        fi
    fi
fi

echo
if [ "$FAILED" -eq 0 ]; then echo "${G}All checks passed.${N}"; else echo "${R}$FAILED check(s) failed.${N}"; fi
[ "$FAILED" -eq 0 ]
