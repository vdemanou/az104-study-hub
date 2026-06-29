#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
readonly BACKUP_DIR="/opt/az104/backups"
install -d -m 0700 "$BACKUP_DIR"
if ! docker container inspect az104-app >/dev/null 2>&1; then
  printf 'az104-app does not exist; backup skipped.
'
  exit 0
fi
if [[ "$(docker inspect --format '{{.State.Running}}' az104-app)" != "true" ]]; then
  printf 'az104-app is not running; backup skipped.
'
  exit 0
fi
name="az104-$(date -u +%Y%m%dT%H%M%SZ).db"
docker exec az104-app python - "$name" <<'PY'
import sqlite3, sys
name=sys.argv[1]
src=sqlite3.connect('/data/az104.db')
dst=sqlite3.connect(f'/data/{name}')
with dst: src.backup(dst)
dst.close(); src.close()
PY
docker cp "az104-app:/data/$name" "$BACKUP_DIR/$name"
docker exec az104-app rm -f "/data/$name"
chmod 0600 "$BACKUP_DIR/$name"
find "$BACKUP_DIR" -type f -name 'az104-*.db' -mtime +14 -delete
printf '%s\n' "$BACKUP_DIR/$name"
