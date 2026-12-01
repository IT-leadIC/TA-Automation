#!/usr/bin/env bash
# Monthly restore test: restore the latest snapshot into a scratch database (never the live one), check
# that the row counts and document count match what was backed up, and verify part of the repository data.
#   sudo deploy/backup/restore-test.sh
# A backup is not counted as working until this passes. The result appears on the administrator's dashboard.
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

work=$(mktemp -d)
scratch="leadic-restore-test-$$"
cleanup() { docker rm -f "$scratch" >/dev/null 2>&1 || true; rm -rf "$work"; }
trap cleanup EXIT

record_failure() {
  write_status restore-test-status.json "{\"finished_at\":\"$(date -u +%FT%TZ)\",\"ok\":false,\"problem\":\"$1\"}" || true
  fail "$1"
}

say "Checking the repository (10% of the data is read back)"
restic_run "$RESTIC_IMAGE" check --read-data-subset=10% || record_failure "repository check failed"

say "Restoring the latest snapshot"
restic_run -v "$work":/restore "$RESTIC_IMAGE" restore latest --tag leadic-recruit --target /restore \
  || record_failure "restic restore failed"
[ -f "$work/staging/db.dump" ] || record_failure "the snapshot has no database dump"
manifest=$(cat "$work/staging/manifest.json")

say "Loading the dump into a scratch PostgreSQL"
docker run -d --name "$scratch" -e POSTGRES_PASSWORD=restore-test -e POSTGRES_DB=restored \
  -v "$work/staging":/dump:ro "$PG_IMAGE" >/dev/null
for _ in $(seq 1 60); do docker exec "$scratch" pg_isready -U postgres -d restored >/dev/null 2>&1 && break; sleep 2; done
docker exec "$scratch" pg_restore -U postgres -d restored --no-owner --exit-on-error /dump/db.dump \
  || record_failure "pg_restore failed"

restored=$(docker exec "$scratch" psql -U postgres -d restored -At -c "
  SELECT json_build_object(
    'users', (SELECT count(*) FROM users),
    'candidates', (SELECT count(*) FROM candidates),
    'job_requirements', (SELECT count(*) FROM job_requirements),
    'candidate_applications', (SELECT count(*) FROM candidate_applications),
    'communications', (SELECT count(*) FROM communications),
    'audit_logs', (SELECT count(*) FROM audit_logs),
    'stored_files', (SELECT count(*) FROM stored_files),
    'alembic', (SELECT version_num FROM alembic_version))")
files=$(find "$work/documents/storage" -type f 2>/dev/null | wc -l)

# Compare without needing jq on the VM: normalise both JSON objects with the PostgreSQL container.
same=$(docker exec "$scratch" psql -U postgres -d restored -At -c \
  "SELECT ('$(printf '%s' "$manifest" | sed "s/'/''/g")'::jsonb -> 'tables') = '$restored'::jsonb")
expected_files=$(docker exec "$scratch" psql -U postgres -d restored -At -c \
  "SELECT ('$(printf '%s' "$manifest" | sed "s/'/''/g")'::jsonb ->> 'document_files')")
[ "$same" = "t" ] || record_failure "restored row counts differ: backed up $(printf '%s' "$manifest"), restored $restored"
[ "$files" = "$expected_files" ] || record_failure "restored $files document files, expected $expected_files"

write_status restore-test-status.json \
  "{\"finished_at\":\"$(date -u +%FT%TZ)\",\"ok\":true,\"tables\":$restored,\"document_files\":$files}"
say "Restore test passed: $restored, $files document files"
