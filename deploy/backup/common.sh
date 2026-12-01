#!/usr/bin/env bash
# Shared settings for the backup scripts. Values come from deploy/backup/backup.env (see backup.env.example)
# or the environment. Nothing here holds a secret: the restic password lives in a file readable by root only.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -f "$HERE/backup.env" ] && . "$HERE/backup.env"

PROJECT="${PROJECT:-leadic-recruit}"                       # docker compose project name
DB_CONTAINER="${DB_CONTAINER:-${PROJECT}-db-1}"
DOCS_VOLUME="${DOCS_VOLUME:-${PROJECT}_documents}"         # resumes, JDs, attachments (+ ops/ status files)
STAGING="${STAGING:-/var/backups/leadic-recruit/staging}"  # the latest database dump, kept on the VM
RESTIC_IMAGE="${RESTIC_IMAGE:-restic/restic:0.17.3}"
PG_IMAGE="${PG_IMAGE:-pgvector/pgvector:pg17}"
: "${RESTIC_REPOSITORY:?Set RESTIC_REPOSITORY (a directory on the backup disk or NAS mount)}"
: "${RESTIC_PASSWORD_FILE:?Set RESTIC_PASSWORD_FILE (a root-only file holding the repository password)}"
KEEP_DAILY="${KEEP_DAILY:-14}"
KEEP_WEEKLY="${KEEP_WEEKLY:-8}"
KEEP_MONTHLY="${KEEP_MONTHLY:-12}"

say() { echo "[$(date -u +%FT%TZ)] $*"; }

# Failures are also printed as GitHub annotations when run in CI.
fail() {
  echo "ERROR: $*" >&2
  [ -n "${GITHUB_ACTIONS:-}" ] && echo "::error title=backup::$*"
  exit 1
}

restic_run() {
  docker run --rm \
    -v "$RESTIC_REPOSITORY":/repo \
    -v "$RESTIC_PASSWORD_FILE":/run/restic-password:ro \
    -e RESTIC_REPOSITORY=/repo -e RESTIC_PASSWORD_FILE=/run/restic-password \
    "$@"
}

db_exec() {
  docker exec -i "$DB_CONTAINER" sh -c "$1"
}

# Write a small JSON status file the application shows on the administrator's dashboard.
write_status() {  # $1 = file name, $2 = JSON
  printf '%s\n' "$2" | docker run --rm -i -v "$DOCS_VOLUME":/data alpine:3.20 \
    sh -c "mkdir -p /data/ops && cat > /data/ops/$1 && chmod 644 /data/ops/$1"
}
