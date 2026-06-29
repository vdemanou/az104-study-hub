#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

[[ ${EUID} -eq 0 ]] || { printf 'Run as root.\n' >&2; exit 1; }
backup="${1:?Usage: az104-restore /opt/az104/backups/az104-TIMESTAMP.db}"
[[ -f "$backup" && ! -L "$backup" ]] || { printf 'Invalid backup.\n' >&2; exit 1; }
sqlite3 "$backup" 'PRAGMA quick_check;' | grep -qx 'ok' || {
  printf 'Backup integrity check failed.\n' >&2
  exit 1
}

docker container inspect az104-app >/dev/null 2>&1 || {
  printf 'az104-app container not found.\n' >&2
  exit 1
}
volume_name="$(docker inspect az104-app --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}')"
image_ref="$(docker inspect az104-app --format '{{.Config.Image}}')"
[[ -n "$volume_name" && -n "$image_ref" ]] || {
  printf 'Unable to resolve the application data volume or image.\n' >&2
  exit 1
}

backup_dir="$(cd -- "$(dirname -- "$backup")" && pwd)"
backup_name="$(basename -- "$backup")"
docker stop az104-app >/dev/null

docker run --rm --user 0 \
  -v "${volume_name}:/data" \
  -v "${backup_dir}:/backup:ro" \
  --entrypoint /bin/sh "$image_ref" -ceu '
    rm -f /data/az104.db /data/az104.db-wal /data/az104.db-shm
    cp "/backup/$1" /data/az104.db
    chown 10001:10001 /data/az104.db
    chmod 0600 /data/az104.db
  ' -- "$backup_name"

docker start az104-app >/dev/null
for _ in $(seq 1 30); do
  health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' az104-app)"
  [[ "$health" == "healthy" ]] && { printf 'Restore completed: %s\n' "$backup"; exit 0; }
  [[ "$health" == "unhealthy" || "$health" == "exited" ]] && break
  sleep 2
done
printf 'Restore copied the database, but the application did not become healthy.\n' >&2
exit 1
