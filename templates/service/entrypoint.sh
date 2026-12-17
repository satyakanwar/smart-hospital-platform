#!/bin/sh
set -e
# Migrations run here only when RUN_MIGRATIONS=true (local Compose). In Azure they run as a
# separate pipeline step (Container Apps job) before traffic moves to the new revision.
if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
  alembic upgrade head
fi
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --no-access-log
