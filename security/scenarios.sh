#!/usr/bin/env bash
# Attack scenarios against the local stack, with their output as evidence:
#   quota            a new API key does not reset the account's quota
#   fragmentation    junk query parameters do not create new Redis cache entries
#   pressure         a full response cache evicts entries, never versions or counters
#   timing           a failed login takes as long for an unknown e-mail as for a real one
#   example secrets  production refuses to start with a password from .env.example
#
# Runs with the rate limits lifted (docker-compose.loadtest.yml) and puts the stack back
# afterwards. Writes docs/security-evidence/scenarios.txt.
#
# Usage: security/scenarios.sh    (about 10 minutes)
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

OUT=docs/security-evidence/scenarios.txt
mkdir -p "$(dirname "$OUT")"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.loadtest.yml)
PASSWORD=$(sed -n 's/^REDIS_PASSWORD=//p' .env)
redis() { docker compose exec -T "$1" redis-cli -a "$PASSWORD" --no-auth-warning "${@:2}"; }
count() { redis "$1" --scan --pattern "$2" | wc -l | tr -d ' '; }

"${COMPOSE[@]}" up -d --wait --force-recreate api nginx >/dev/null 2>&1
NET=$(docker network ls --format '{{.Name}}' | grep 'turkiye-data-gateway_internal$')
scenario() {
  docker run --rm --network "$NET" -v "$PWD/security:/security:ro" python:3.13-slim \
    python /security/scenarios.py http://nginx:8080 "$1"
}

{
  echo "Attack scenarios, $(date -u +%Y-%m-%dT%H:%MZ), commit $(git rev-parse --short HEAD)"

  echo; echo "## Quota reset by key rotation"
  scenario quota

  echo; echo "## Cache fragmentation with junk parameters"
  scenario fragmentation

  echo; echo "## Memory pressure on the response cache"
  # 1 MB above what the cache already holds, so the load below is sure to fill it.
  used=$(redis redis-cache info memory | sed -n 's/^used_memory:\([0-9]*\).*/\1/p')
  limit=$((used + 1024 * 1024))
  redis redis-cache config set maxmemory "$limit" >/dev/null
  versions_before=$(count redis 'cache:ver:*')
  evicted_before=$(redis redis-cache info stats | sed -n 's/^evicted_keys:\([0-9]*\).*/\1/p')
  scenario pressure-load
  evicted_after=$(redis redis-cache info stats | sed -n 's/^evicted_keys:\([0-9]*\).*/\1/p')
  versions_after=$(count redis 'cache:ver:*')
  echo "redis-cache: maxmemory $((limit / 1024)) kB (1 MB above its use), $((evicted_after - evicted_before)) entries evicted"
  echo "redis (noeviction): $versions_before cache versions before, $versions_after after;" \
       "policy $(redis redis config get maxmemory-policy | tail -n 1)"
  if [ "$((evicted_after - evicted_before))" -gt 0 ] && [ "$versions_after" -ge "$versions_before" ]; then
    echo "PASS  entries were evicted, every version stayed"
  else
    echo "FAIL  expected evictions in redis-cache and no lost version in redis"
  fi
  redis redis-cache config set maxmemory 256mb >/dev/null

  echo; echo "## Timing of failed logins (account enumeration)"
  scenario timing

  echo; echo "## Production with an example password"
  if docker compose run --rm --no-deps -e ENVIRONMENT=production \
      -e DATABASE_URL=postgresql+psycopg://gateway:change-me-db@db:5432/gateway \
      api python -c "import app.main" >/tmp/example-secret.log 2>&1; then
    echo "FAIL  the API started with DATABASE_URL=...change-me-db..."
  else
    grep -o 'RuntimeError: .*' /tmp/example-secret.log | head -n 1
    echo "PASS  the API refused to start"
  fi
} 2>&1 | tee "$OUT"

docker compose up -d --force-recreate api nginx >/dev/null 2>&1
echo "Evidence: $OUT"
