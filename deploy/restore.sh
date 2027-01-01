#!/usr/bin/env bash
# Restores the database from a backup made by deploy/backup.sh.
#
#   sudo ./deploy/restore.sh backups/gateway-20270110T033000Z.dump
#
# Everything in the database is replaced by the backup. The services that write to it
# are stopped during the restore, and the response cache is emptied afterwards so no
# answer from before the restore is served.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

file="${1:-}"
[ -f "$file" ] || { echo "usage: $0 backups/<file>.dump" >&2; exit 2; }
docker compose exec -T db pg_restore --list < "$file" > /dev/null \
    || { echo "$file is not a readable pg_dump archive" >&2; exit 1; }

if [ "${2:-}" != --yes ]; then
    read -r -p "Replace the whole database with $file? Type 'restore' to continue: " answer
    [ "$answer" = restore ] || exit 1
fi

# A safety copy of the current state, in case the wrong file was picked.
"$ROOT/deploy/backup.sh"

docker compose stop api worker beat
docker compose exec -T db sh -c \
    'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --single-transaction' \
    < "$file"
# Empty the response cache, which holds only entries computed from the old data. The
# other instance (redis) is left alone: it holds the cache versions, the rate limit
# counters and the task queue, and resetting the versions to 0 is exactly what would let
# an old entry be served as current.
docker compose exec -T redis-cache sh -c 'redis-cli -a "$REDIS_PASSWORD" --no-auth-warning FLUSHALL' > /dev/null
docker compose up -d api worker beat
echo "restored $file; response cache emptied"
