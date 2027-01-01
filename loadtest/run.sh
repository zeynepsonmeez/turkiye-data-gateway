#!/usr/bin/env bash
# Measures the same workload three ways and writes docs/PERFORMANCE.md:
#   no-cache     straight to the API, Redis response cache off
#   redis        straight to the API, Redis response cache on
#   redis-nginx  through nginx, with its 2 s micro-cache in front
#
# For each it also measures service time with a single client (no queueing).
#
# Usage: loadtest/run.sh            (50 clients, 60 s per scenario after a 15 s warm-up)
#        USERS=100 DURATION=120s loadtest/run.sh
set -euo pipefail
# Git Bash on Windows rewrites container paths such as /loadtest into Windows paths;
# this turns that off. It has no effect elsewhere.
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

USERS="${USERS:-50}"
DURATION="${DURATION:-60s}"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.loadtest.yml --profile loadtest)

mkdir -p loadtest/results
# Measure the code in this checkout, not whatever images were built last.
"${COMPOSE[@]}" build api nginx locust >/dev/null

scenario() {
  local mode=$1 host=$2 cache=$3
  echo "== $mode ($host, response cache: $cache)"
  RESPONSE_CACHE_ENABLED=$cache "${COMPOSE[@]}" up -d --wait api nginx >/dev/null
  # Warm-up, not recorded: connection pools, caches and query plans settle.
  "${COMPOSE[@]}" run --rm -e LOADTEST_MODE=warmup locust -f /loadtest/locustfile.py \
    --headless -u "$USERS" -r "$USERS" -t 15s -H "$host" --only-summary >/dev/null 2>&1
  "${COMPOSE[@]}" run --rm -e LOADTEST_MODE="$mode" locust -f /loadtest/locustfile.py \
    --headless -u "$USERS" -r "$USERS" -t "$DURATION" -H "$host" \
    --csv "/results/$mode" --only-summary 2>&1 | grep -E "Aggregated|^Type" || true
}

# Service time: one client, so no request waits behind another.
service_time() {
  local mode=$1 host=$2 cache=$3
  echo "== $mode, single client"
  RESPONSE_CACHE_ENABLED=$cache "${COMPOSE[@]}" up -d --wait api nginx >/dev/null
  "${COMPOSE[@]}" run --rm -e LOADTEST_MODE="$mode-single" locust -f /loadtest/locustfile.py \
    --headless -u 1 -r 1 -t 20s -H "$host" --csv "/results/$mode-single" --only-summary \
    >/dev/null 2>&1
}

scenario no-cache http://api:8000 false
service_time no-cache http://api:8000 false
scenario redis http://api:8000 true
service_time redis http://api:8000 true
scenario redis-nginx http://nginx:8080 true
service_time redis-nginx http://nginx:8080 true

"${COMPOSE[@]}" run --rm --entrypoint python \
  -e USERS="$USERS" -e DURATION="$DURATION" -e API_WORKERS="${API_WORKERS:-2}" \
  locust /loadtest/report.py

# Back to the normal stack: production nginx limits, cache on.
docker compose up -d api nginx >/dev/null
echo "Report: docs/PERFORMANCE.md"
