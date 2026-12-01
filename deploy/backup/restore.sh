#!/usr/bin/env bash
# DISASTER RECOVERY: replace the live database and documents with a snapshot.
#   sudo deploy/backup/restore.sh --snapshot latest --yes-replace-live-data
# Use only after a decision by the system owner; take a fresh backup first if the live system still runs.
# Steps: stop the application, restore documents and database, start, check readiness.
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

snapshot="latest"
confirmed=no
while [ $# -gt 0 ]; do
  case "$1" in
    --snapshot) snapshot="$2"; shift 2 ;;
    --yes-replace-live-data) confirmed=yes; shift ;;
    *) fail "unknown option $1" ;;
  esac
done
[ "$confirmed" = yes ] || fail "This replaces live data. Re-run with --yes-replace-live-data."
COMPOSE=(docker compose -p "$PROJECT" -f "${COMPOSE_FILE:-$HERE/../docker-compose.yml}" --env-file "${ENV_FILE:-$HERE/../../.env}")

work=$(mktemp -d)
trap 'rm -rf "$work" || true' EXIT

say "Restoring snapshot $snapshot to a working folder"
restic_run -v "$work":/restore "$RESTIC_IMAGE" restore "$snapshot" --tag leadic-recruit --target /restore \
  || fail "restic restore failed"
[ -f "$work/staging/db.dump" ] || fail "the snapshot has no database dump"

say "Stopping the application (the database keeps running)"
"${COMPOSE[@]}" stop web api worker scheduler

say "Restoring documents"
docker run --rm -v "$DOCS_VOLUME":/data -v "$work/documents":/from:ro alpine:3.20 \
  sh -c 'find /data -mindepth 1 -delete && cp -a /from/. /data/' || fail "document restore failed"

say "Restoring the database"
docker cp "$work/staging/db.dump" "$DB_CONTAINER":/tmp/restore.dump
db_exec 'dropdb -U "$POSTGRES_USER" --if-exists --force "$POSTGRES_DB" \
  && createdb -U "$POSTGRES_USER" "$POSTGRES_DB" \
  && pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error /tmp/restore.dump \
  && rm -f /tmp/restore.dump' || fail "database restore failed"

say "Starting the application"
"${COMPOSE[@]}" up -d
for _ in $(seq 1 60); do
  docker exec "${PROJECT}-api-1" python -c "import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/readyz',timeout=3).status==200 else 1)" \
    2>/dev/null && { say "Restore complete; the application is ready."; exit 0; }
  sleep 5
done
fail "the application did not become ready after the restore; check: docker compose logs api"
