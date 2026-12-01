#!/usr/bin/env bash
# Nightly backup: a consistent database dump plus the documents, as one encrypted restic snapshot.
#   sudo deploy/backup/backup.sh
# Keeps 14 daily, 8 weekly and 12 monthly snapshots. Optional second copy (off-site) with
# RESTIC_COPY_REPOSITORY and RESTIC_COPY_PASSWORD_FILE.
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

started=$(date -u +%FT%TZ)
mkdir -p "$STAGING" "$RESTIC_REPOSITORY"
chmod 700 "$STAGING"

say "Dumping the database"
db_exec 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner' > "$STAGING/db.dump.part" \
  || fail "pg_dump failed"
mv "$STAGING/db.dump.part" "$STAGING/db.dump"

# What the restore test must find again: row counts of the main tables and the number of documents.
counts=$(db_exec 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -c "
  SELECT json_build_object(
    '\''users'\'', (SELECT count(*) FROM users),
    '\''candidates'\'', (SELECT count(*) FROM candidates),
    '\''job_requirements'\'', (SELECT count(*) FROM job_requirements),
    '\''candidate_applications'\'', (SELECT count(*) FROM candidate_applications),
    '\''communications'\'', (SELECT count(*) FROM communications),
    '\''audit_logs'\'', (SELECT count(*) FROM audit_logs),
    '\''stored_files'\'', (SELECT count(*) FROM stored_files),
    '\''alembic'\'', (SELECT version_num FROM alembic_version))"') || fail "could not count rows"
files=$(docker run --rm -v "$DOCS_VOLUME":/documents:ro alpine:3.20 sh -c 'find /documents/storage -type f 2>/dev/null | wc -l')
printf '{"taken_at":"%s","tables":%s,"document_files":%s}\n' "$started" "$counts" "$files" > "$STAGING/manifest.json"

if ! restic_run "$RESTIC_IMAGE" cat config >/dev/null 2>&1; then
  say "Creating the backup repository"
  restic_run "$RESTIC_IMAGE" init || fail "restic init failed"
fi

say "Taking the snapshot"
restic_run -v "$STAGING":/staging:ro -v "$DOCS_VOLUME":/documents:ro "$RESTIC_IMAGE" \
  backup --tag leadic-recruit --host leadic-recruit /staging /documents || fail "restic backup failed"
restic_run "$RESTIC_IMAGE" forget --tag leadic-recruit --host leadic-recruit \
  --keep-daily "$KEEP_DAILY" --keep-weekly "$KEEP_WEEKLY" --keep-monthly "$KEEP_MONTHLY" --prune \
  || fail "restic forget/prune failed"

if [ -n "${RESTIC_COPY_REPOSITORY:-}" ]; then
  say "Copying to the second repository"
  docker run --rm -v "$RESTIC_REPOSITORY":/repo -v "$RESTIC_PASSWORD_FILE":/run/p1:ro \
    -v "$RESTIC_COPY_REPOSITORY":/repo2 -v "${RESTIC_COPY_PASSWORD_FILE:?}":/run/p2:ro \
    -e RESTIC_REPOSITORY=/repo2 -e RESTIC_PASSWORD_FILE=/run/p2 \
    -e RESTIC_FROM_REPOSITORY=/repo -e RESTIC_FROM_PASSWORD_FILE=/run/p1 \
    "$RESTIC_IMAGE" copy --tag leadic-recruit || fail "copy to the second repository failed"
fi

size=$(stat -c %s "$STAGING/db.dump")
write_status backup-status.json \
  "{\"finished_at\":\"$(date -u +%FT%TZ)\",\"ok\":true,\"database_bytes\":$size,\"document_files\":$files}"
say "Backup complete (database dump $size bytes, $files document files)"
