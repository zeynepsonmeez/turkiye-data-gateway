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
docker compose exec -T redis sh -c 'redis-cli -a "$REDIS_PASSWORD" --no-auth-warning -n 0 FLUSHDB' > /dev/null
docker compose up -d api worker beat
echo "restored $file; response cache emptied"
