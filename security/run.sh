#!/usr/bin/env bash
# Runs every security check against this checkout and writes security/results/SUMMARY.md.
#
#   static    Bandit (code), pip-audit (the Python lock file), npm audit (JavaScript
#             dependencies), Gitleaks (secrets in the whole git history), Trivy (every
#             image that is deployed)
#   dynamic   OWASP ZAP: API scan from the OpenAPI schema, anonymous and signed in, and a
#             baseline scan of the web app; sqlmap against the login body, the query and
#             path parameters and the account endpoints (signed in); a live check of
#             object-level authorisation between two accounts
#
# The dynamic scans run with rate limits lifted (docker-compose.loadtest.yml): throttled
# responses next to normal ones make scanners report injection that is not there. The
# stack is put back to its normal configuration at the end.
#
# Every tool runs at a fixed version, so a result can be reproduced. docs/SECURITY.md
# lists them; change them here and there together.
#
# Usage: security/run.sh          (about 20 minutes)
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: keep container paths as they are
cd "$(dirname "$0")/.."

TRIVY_IMAGE=aquasec/trivy:0.77.0
GITLEAKS_IMAGE=zricethezav/gitleaks:v8.30.1
ZAP_IMAGE=zaproxy/zap-stable:2.17.1
BANDIT=bandit==1.9.4
PIP_AUDIT=pip-audit==2.10.1
SQLMAP=sqlmap==1.10.12

OUT=security/results
rm -rf "$OUT" && mkdir -p "$OUT"/{zap,sqlmap} && chmod -R 777 "$OUT"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.loadtest.yml)
# shellcheck disable=SC2054  # HIGH,CRITICAL is one argument: Trivy's severity list
TRIVY=(docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v trivy-cache:/root/.cache
       -v "$PWD/.trivyignore:/.trivyignore:ro" "$TRIVY_IMAGE" image --quiet
       --severity HIGH,CRITICAL --ignore-unfixed --ignorefile /.trivyignore --format json)

step() { echo "== $*"; }

step "build images"
docker compose build >/dev/null
docker build -q -t turkiye-data-gateway-certbot docker/certbot >/dev/null

step "bandit"
docker run --rm -v "$PWD/backend:/src:ro" python:3.13-slim sh -c \
  "pip install -q --root-user-action=ignore '$BANDIT' 2>/dev/null; bandit -q -r /src/app -f json" \
  > "$OUT/bandit.json" || true

step "pip-audit (the lock file the images install)"
docker run --rm -v "$PWD/backend:/src:ro" python:3.13-slim sh -c \
  "pip install -q --root-user-action=ignore '$PIP_AUDIT' 2>/dev/null; pip-audit --require-hashes -r /src/requirements.lock -f json" \
  > "$OUT/pip-audit.json" 2>/dev/null || true

step "npm audit"
docker run --rm -v "$PWD/frontend:/web:ro" -w /web node:24-alpine \
  npm audit --json > "$OUT/npm-audit.json" 2>/dev/null || true

step "gitleaks (full history)"
docker run --rm -v "$PWD:/repo:ro" -v "$PWD/$OUT:/out" "$GITLEAKS_IMAGE" \
  git /repo --no-banner --report-format json --report-path /out/gitleaks.json >/dev/null 2>&1 || true

step "trivy"
for image in api nginx db redis certbot; do
  skip=()
  # gosu only drops privileges at start-up; see docs/SECURITY.md.
  [ "$image" = db ] && skip=(--skip-files /usr/local/bin/gosu)
  "${TRIVY[@]}" "${skip[@]}" "turkiye-data-gateway-$image" > "$OUT/trivy-$image.json" 2>/dev/null || true
done

step "start the stack with rate limits lifted"
"${COMPOSE[@]}" up -d --wait --force-recreate api nginx >/dev/null 2>&1
NET=$(docker network ls --format '{{.Name}}' | grep 'turkiye-data-gateway_internal$')
PY=(docker run --rm --network "$NET" -v "$PWD/security:/security:ro" -v "$PWD/$OUT:/out" python:3.13-slim)
ZAP=(docker run --rm --network "$NET" -v "$PWD/$OUT/zap:/zap/wrk:rw")

step "accounts and object-level authorisation"
"${PY[@]}" python /security/accounts.py http://nginx:8080 /out > /dev/null
field() { "${PY[@]}" python -c "import json; print(json.load(open('/out/scan-accounts.json'))['$1'])"; }
TOKEN=$(field token)
KEY_ID=$(field key_id)

step "zap api scan (anonymous)"
"${ZAP[@]}" "$ZAP_IMAGE" zap-api-scan.py -t http://nginx:8080/openapi.json -f openapi -I \
  -r api-scan.html -J api-scan.json > "$OUT/zap/api-scan.log" 2>&1 || true

step "zap api scan (signed in)"
# Logout would revoke the scan's own session halfway through, so it is left out; the
# tests cover it. ZAP adds the header to every request it sends (ZAP_AUTH_HEADER_VALUE).
"${PY[@]}" python -c '
import json, urllib.request
schema = json.load(urllib.request.urlopen("http://nginx:8080/openapi.json"))
schema["paths"].pop("/v1/auth/logout")
json.dump(schema, open("/out/zap/openapi-signed-in.json", "w"))'
SINCE=$(date -u +%Y-%m-%dT%H:%M:%SZ)
"${ZAP[@]}" -e ZAP_AUTH_HEADER=Authorization -e ZAP_AUTH_HEADER_VALUE="Bearer $TOKEN" "$ZAP_IMAGE" \
  zap-api-scan.py -t openapi-signed-in.json -f openapi -O http://nginx:8080 -I \
  -r api-scan-signed-in.html -J api-scan-signed-in.json > "$OUT/zap/api-scan-signed-in.log" 2>&1 || true
# Proof that the scan was signed in: what the account endpoints answered while it ran.
# Only 401s would mean the header never arrived, and the scan would not count.
docker compose logs --no-log-prefix --since "$SINCE" nginx 2>/dev/null \
  | grep -oE '"(GET|POST|DELETE) /v1/me[^ ]* HTTP/[0-9.]+" [0-9]{3}' \
  | awk '{print $1, $NF}' | tr -d '"' | sort | uniq -c | sort -rn > "$OUT/zap/signed-in-coverage.txt" || true

step "zap baseline scan"
"${ZAP[@]}" "$ZAP_IMAGE" zap-baseline.py -t http://nginx:8080/ -j -I \
  -r baseline.html -J baseline.json > "$OUT/zap/baseline.log" 2>&1 || true

step "sqlmap"
docker run --rm --network "$NET" -v "$PWD/$OUT/sqlmap:/out" -e TOKEN="$TOKEN" -e KEY_ID="$KEY_ID" \
  -e SQLMAP="$SQLMAP" python:3.13-slim sh -c '
  pip install -q --root-user-action=ignore "$SQLMAP" 2>/dev/null
  S="sqlmap --batch --level=3 --risk=2 --threads=4 --flush-session --disable-coloring --output-dir=/out"
  scan() { name=$1; shift; echo "### $name"; $S "$@" 2>&1 | grep -E "injectable|is vulnerable|all tested parameters" | sort -u; }
  scan "POST /v1/auth/login (JSON)" -u http://nginx:8080/v1/auth/login --ignore-code=401 \
       --data "{\"email\":\"nobody@example.com\",\"password\":\"x\"}" --headers "Content-Type: application/json"
  scan "GET /v1/quakes" -u "http://nginx:8080/v1/quakes?min_mag=3&source=afad&bbox=25,35,45,42&limit=5"
  scan "GET /v1/quakes/near" -u "http://nginx:8080/v1/quakes/near?lat=39&lon=35&radius_km=100"
  scan "GET /v1/fx/rates" -u "http://nginx:8080/v1/fx/rates?codes=USD&date=2026-12-31"
  scan "GET /v1/air/stations/{id}/readings" -u "http://nginx:8080/v1/air/stations/1*/readings"
  AUTH="Authorization: Bearer $TOKEN"
  scan "POST /v1/me/keys (JSON, signed in)" -u http://nginx:8080/v1/me/keys --ignore-code=409 \
       --data "{\"name\":\"sqlmap\"}" --headers "$(printf "Content-Type: application/json\n%s" "$AUTH")"
  scan "DELETE /v1/me/keys/{id} (signed in)" -u "http://nginx:8080/v1/me/keys/${KEY_ID}*" \
       --method DELETE --ignore-code=404 --headers "$AUTH"
' > "$OUT/sqlmap/summary.txt" 2>&1 || true

step "restore the normal stack"
docker compose up -d --force-recreate api nginx >/dev/null 2>&1

step "summary"
docker run --rm -v "$PWD/security:/security" python:3.13-slim python /security/summarize.py

step "evidence (docs/security-evidence, secrets redacted)"
# The scan account's token and key may appear in request dumps; they are replaced before
# anything is copied, and the copy is checked with Gitleaks.
EVIDENCE=docs/security-evidence
rm -rf "$EVIDENCE" && mkdir -p "$EVIDENCE"
# Trivy's full report (every package and the image configuration, up to 1 MB) is cut down
# to its findings.
for image in api nginx db redis certbot; do
  "${PY[@]}" python /security/trivy_findings.py "/out/trivy-$image.json" "/out/trivy-$image.findings.json"
done
for f in SUMMARY.md bandit.json pip-audit.json npm-audit.json gitleaks.json zap/api-scan.json \
         zap/api-scan-signed-in.json zap/baseline.json zap/signed-in-coverage.txt bola.txt \
         sqlmap/summary.txt trivy-api.findings.json trivy-nginx.findings.json \
         trivy-db.findings.json trivy-redis.findings.json trivy-certbot.findings.json; do
  [ -f "$OUT/$f" ] || continue
  sed -E -e "s/$TOKEN/<scan-session-token>/g" -e 's/tdgs_[A-Za-z0-9_-]{20,}/<session-token>/g' \
      -e 's/tdg_[0-9a-f]{8}_[A-Za-z0-9_-]{20,}/<api-key>/g' "$OUT/$f" > "$EVIDENCE/${f//\//-}"
done
rm -f "$OUT/scan-accounts.json"
docker run --rm -v "$PWD/$EVIDENCE:/e:ro" "$GITLEAKS_IMAGE" dir /e --no-banner >/dev/null 2>&1 \
  || { echo "Gitleaks found a secret in $EVIDENCE; not safe to commit" >&2; exit 1; }
echo "Summary: $OUT/SUMMARY.md   Evidence: $EVIDENCE/"
