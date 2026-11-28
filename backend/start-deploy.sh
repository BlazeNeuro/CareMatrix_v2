#!/usr/bin/env sh
set -eu

alembic upgrade head
python -m app.services.seed

if [ "${RUN_EMBEDDED_CELERY:-false}" = "true" ]; then
  celery -A app.workers.celery_app worker --loglevel=warning --concurrency=1 &
fi

exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"
