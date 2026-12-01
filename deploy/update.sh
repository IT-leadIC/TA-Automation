#!/usr/bin/env bash
# Update to the latest approved version: backup -> keep the current images for rollback -> build -> start
# (the api container applies database migrations) -> readiness check.
#   sudo deploy/update.sh            (from the repository folder on the VM, after `git pull`)
# Roll back (code only):  sudo deploy/update.sh --rollback
# If a migration changed the database, rolling back the code also needs the backup taken here
# (deploy/backup/restore.sh).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
COMPOSE=(docker compose -f docker-compose.yml --env-file ../.env)

ready() {
  for _ in $(seq 1 60); do
    docker exec leadic-recruit-api-1 python -c "import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/readyz',timeout=3).status==200 else 1)" \
      2>/dev/null && return 0
    sleep 5
  done
  return 1
}

if [ "${1:-}" = "--rollback" ]; then
  for img in leadic-recruit-backend leadic-recruit-web; do
    docker image inspect "$img:previous" >/dev/null || { echo "No previous image of $img to roll back to." >&2; exit 1; }
    docker tag "$img:previous" "$img:latest"
  done
  "${COMPOSE[@]}" up -d --no-build
  ready && echo "Rolled back to the previous version." || { echo "Not ready after rollback; check logs." >&2; exit 1; }
  exit 0
fi

echo "1/4 Backup before the update"
./backup/backup.sh

echo "2/4 Keeping the running version for rollback"
for img in leadic-recruit-backend leadic-recruit-web; do
  docker image inspect "$img:latest" >/dev/null 2>&1 && docker tag "$img:latest" "$img:previous"
done

echo "3/4 Building and starting"
"${COMPOSE[@]}" build --pull
"${COMPOSE[@]}" up -d

echo "4/4 Readiness"
if ready; then
  echo "Update complete. Smoke test: sign in, open a candidate, open the dashboard."
else
  echo "Not ready. Logs: docker compose -f deploy/docker-compose.yml logs api --tail 100" >&2
  echo "Roll back with: sudo deploy/update.sh --rollback" >&2
  exit 1
fi
