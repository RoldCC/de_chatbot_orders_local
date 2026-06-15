#!/bin/sh
# pg_dump backup script — invoked by supercronic on schedule.
# Saves a plain-SQL dump and removes files older than BACKUP_RETENTION_DAYS.
set -e

DATE=$(date +%Y-%m-%d)
FILE="/backups/backup_${DATE}.sql"
DSN="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}"

echo "[backup] Starting pg_dump for ${DATE}"
pg_dump "$DSN" > "$FILE"
echo "[backup] Saved: $FILE ($(wc -c < "$FILE") bytes)"

# Prune backups older than BACKUP_RETENTION_DAYS (default 7).
find /backups -name "backup_*.sql" -mtime "+${BACKUP_RETENTION_DAYS:-7}" -delete
echo "[backup] Pruned files older than ${BACKUP_RETENTION_DAYS:-7} days"
