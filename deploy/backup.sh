#!/usr/bin/env bash
# Dumps the database into backups/, keeping the newest 14. Run by cron every night
# (deploy/install.sh sets it up) and by install.sh before an update.
#
#   sudo ./deploy/backup.sh
#
# Copy backups/ off the server now and then: a backup on the same disk does not survive
# the disk.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
KEEP="${KEEP:-14}"

mkdir -p backups
chmod 700 backups
file="backups/gateway-$(date -u +%Y%m%dT%H%M%SZ).dump"

# Custom format: compressed, and pg_restore can restore all of it or single tables.
# Written under a temporary name so that a failed dump never looks like a backup.
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$file.partial"
# A readable table of contents means the archive is complete.
docker compose exec -T db pg_restore --list < "$file.partial" > /dev/null
mv "$file.partial" "$file"
chmod 600 "$file"
echo "$(date -u +%FT%TZ) backup: $file ($(du -h "$file" | cut -f1))"

# Remove all but the newest $KEEP backups.
# shellcheck disable=SC2012  # the names are our own timestamps, without spaces
ls -1t backups/gateway-*.dump | tail -n +"$((KEEP + 1))" | xargs -r rm -f --
