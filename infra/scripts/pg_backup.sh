#!/bin/sh
# Periodic pg_dump for the shared Postgres instance (legalai + legalai_java DBs).
# Runs in a loop inside the postgres-backup container — no host cron needed.
# Env: PGHOST/PGUSER/PGPASSWORD/PGDATABASE (connection), BACKUP_RETENTION_DAYS,
# BACKUP_INTERVAL_SECONDS. Dumps land in /backups (volume postgres_backups).
set -eu

RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
INTERVAL_SECONDS="${BACKUP_INTERVAL_SECONDS:-86400}"
BACKUP_DIR="/backups"

mkdir -p "$BACKUP_DIR"

backup_once() {
    ts=$(date -u +%Y%m%dT%H%M%SZ)
    for db in legalai legalai_java; do
        out="$BACKUP_DIR/${db}_${ts}.sql.gz"
        echo "[pg_backup] dumping $db -> $out"
        if pg_dump -h "$PGHOST" -U "$PGUSER" -d "$db" | gzip > "$out.tmp"; then
            mv "$out.tmp" "$out"
        else
            echo "[pg_backup] WARNING: dump of $db failed, skipping" >&2
            rm -f "$out.tmp"
        fi
    done
    echo "[pg_backup] pruning backups older than ${RETENTION_DAYS}d"
    find "$BACKUP_DIR" -name '*.sql.gz' -mtime +"$RETENTION_DAYS" -delete
}

echo "[pg_backup] starting — interval=${INTERVAL_SECONDS}s retention=${RETENTION_DAYS}d dir=$BACKUP_DIR"
while true; do
    backup_once || echo "[pg_backup] WARNING: backup cycle failed, will retry next interval" >&2
    sleep "$INTERVAL_SECONDS"
done
