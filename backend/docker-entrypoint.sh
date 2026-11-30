#!/bin/sh
# Role selector for the single backend image.
#   api        migrate (serialised by an advisory lock), sync permissions, serve HTTP
#   worker     Celery worker; QUEUES selects queues (default: default,ai,ingest)
#   scheduler  Celery beat (run exactly ONE instance)
#   cli ...    operator commands, e.g. `cli create-admin --email x --name "Y"`
set -eu

role="${1:-api}"
[ "$#" -gt 0 ] && shift

case "$role" in
  api)
    alembic upgrade head
    python -m app.cli sync-permissions
    python -m app.cli sync-reference-data
    exec uvicorn app.asgi:app --host 0.0.0.0 --port 8000 \
      --workers "${API_WORKERS:-4}" --no-server-header --no-access-log
    ;;
  worker)
    exec celery -A app.workers.celery_app worker \
      --queues "${QUEUES:-default,ai,ingest}" --concurrency "${WORKER_CONCURRENCY:-2}" --loglevel INFO
    ;;
  scheduler)
    exec celery -A app.workers.celery_app beat --schedule /tmp/celerybeat-schedule --loglevel INFO
    ;;
  cli)
    exec python -m app.cli "$@"
    ;;
  *)
    exec "$role" "$@"
    ;;
esac
