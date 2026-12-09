#!/usr/bin/env bash
# Backup database ke folder deploy/backups dan menghapus backup lebih tua dari KEEP_DAYS.
#
# Pasang di cron (crontab -e), contoh setiap hari pukul 02.30:
#   30 2 * * * /home/deploy/inventaris/deploy/scripts/backup.sh >> /home/deploy/backup-inventaris.log 2>&1
set -euo pipefail

cd "$(dirname "$0")/.."
COMPOSE=(docker compose -f compose.prod.yaml)
BACKUP_DIR="backups"
KEEP_DAYS="${KEEP_DAYS:-14}"
DATABASES=(inventaris)

mkdir -p "$BACKUP_DIR"
TS=$(date +%Y%m%d-%H%M%S)

for db in "${DATABASES[@]}"; do
  out="${BACKUP_DIR}/${db}-${TS}.dump"
  "${COMPOSE[@]}" exec -T db pg_dump -U postgres --format=custom -f "/tmp/${db}.dump" "$db"
  "${COMPOSE[@]}" cp "db:/tmp/${db}.dump" "$out"
  "${COMPOSE[@]}" exec -T db rm -f "/tmp/${db}.dump"
  echo "$(date '+%F %T') backup OK: ${out} ($(du -h "$out" | cut -f1))"
done

find "$BACKUP_DIR" -name '*.dump' -type f -mtime +"$KEEP_DAYS" -delete
