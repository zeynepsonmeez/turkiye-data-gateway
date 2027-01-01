#!/usr/bin/env bash
# Runs every security check against this checkout and writes security/results/SUMMARY.md.
#
#   static    Bandit (code), pip-audit and npm audit (dependencies), Gitleaks (secrets in the
#             whole git history), Trivy (every image that is deployed)
#   dynamic   OWASP ZAP API scan (from the OpenAPI schema) and baseline scan (web app),
#             sqlmap against the login form and the query and path parameters
#
# The dynamic scans run with rate limits lifted (docker-compose.loadtest.yml): throttled
# responses next to normal ones make scanners report injection that is not there. The
# stack is put back to its normal configuration at the end.
#
# Usage: security/run.sh          (about 15 minutes)
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: keep container paths as they are
cd "$(dirname "$0")/.."

OUT=security/results
rm -rf "$OUT" && mkdir -p "$OUT"/{zap,sqlmap} && chmod -R 777 "$OUT"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.loadtest.yml)
# shellcheck disable=SC2054  # HIGH,CRITICAL is one argument: Trivy's severity list
TRIVY=(docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v trivy-cache:/root/.cache
       -v "$PWD/.trivyignore:/.trivyignore:ro" aquasec/trivy:latest image --quiet
       --severity HIGH,CRITICAL --ignore-unfixed --ignorefile /.trivyignore --format json)

step() { echo "== $*"; }

step "build images"
docker compose build >/dev/null
docker compose --profile test build tests >/dev/null

step "bandit"
docker run --rm -v "$PWD/backend:/src:ro" python:3.13-slim sh -c \
  "pip install -q 'bandit>=1.8' 2>/dev/null; bandit -q -r /src/app -f json" > "$OUT/bandit.json" || true

step "pip-audit"
docker compose --profile test run --rm --no-deps tests sh -c \
  "pip install -q pip-audit 2>/dev/null; python -m pip_audit --skip-editable -f json" \
  > "$OUT/pip-audit.json" 2>/dev/null || true

step "npm audit"
docker run --rm -v "$PWD/frontend:/web:ro" -w /web node:24-alpine \
  npm audit --json > "$OUT/npm-audit.json" 2>/dev/null || true

step "gitleaks (full history)"
docker run --rm -v "$PWD:/repo:ro" -v "$PWD/$OUT:/out" zricethezav/gitleaks:latest \
  git /repo --no-banner --report-format json --report-path /out/gitleaks.json >/dev/null 2>&1 || true

step "trivy"
for image in api nginx db redis; do
  skip=()
  # gosu only drops privileges at start-up; see docs/SECURITY.md.
  [ "$image" = db ] && skip=(--skip-files /usr/local/bin/gosu)
  "${TRIVY[@]}" "${skip[@]}" "turkiye-data-gateway-$image" > "$OUT/trivy-$image.json" 2>/dev/null || true
done

step "start the stack with rate limits lifted"
"${COMPOSE[@]}" up -d --wait --force-recreate api nginx >/dev/null 2>&1
NET=$(docker network ls --format '{{.Name}}' | grep 'turkiye-data-gateway_internal$')
ZAP=(docker run --rm --network "$NET" -v "$PWD/$OUT/zap:/zap/wrk:rw" ghcr.io/zaproxy/zaproxy:stable)

step "zap api scan"
"${ZAP[@]}" zap-api-scan.py -t http://nginx:8080/openapi.json -f openapi -I \
  -r api-scan.html -J api-scan.json > "$OUT/zap/api-scan.log" 2>&1 || true

step "zap baseline scan"
"${ZAP[@]}" zap-baseline.py -t http://nginx:8080/ -j -I \
  -r baseline.html -J baseline.json > "$OUT/zap/baseline.log" 2>&1 || true

step "sqlmap"
docker run --rm --network "$NET" -v "$PWD/$OUT/sqlmap:/out" python:3.13-slim sh -c '
  pip install -q sqlmap 2>/dev/null
  S="sqlmap --batch --level=3 --risk=2 --threads=4 --flush-session --disable-coloring --output-dir=/out"
  scan() { name=$1; shift; echo "### $name"; $S "$@" 2>&1 | grep -E "injectable|is vulnerable|all tested parameters" | sort -u; }
  scan "POST /v1/auth/login (JSON)" -u http://nginx:8080/v1/auth/login --ignore-code=401 \
       --data "{\"email\":\"nobody@example.com\",\"password\":\"x\"}" --headers "Content-Type: application/json"
  scan "GET /v1/quakes" -u "http://nginx:8080/v1/quakes?min_mag=3&source=afad&bbox=25,35,45,42&limit=5"
  scan "GET /v1/quakes/near" -u "http://nginx:8080/v1/quakes/near?lat=39&lon=35&radius_km=100"
  scan "GET /v1/fx/rates" -u "http://nginx:8080/v1/fx/rates?codes=USD&date=2026-12-31"
  scan "GET /v1/air/stations/{id}/readings" -u "http://nginx:8080/v1/air/stations/1*/readings"
' > "$OUT/sqlmap/summary.txt" 2>&1 || true

step "restore the normal stack"
docker compose up -d --force-recreate api nginx >/dev/null 2>&1

step "summary"
docker run --rm -v "$PWD/security:/security" python:3.13-slim python /security/summarize.py
echo "Summary: $OUT/SUMMARY.md"
