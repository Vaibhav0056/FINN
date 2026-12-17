#!/bin/sh
# Boot FINN. Migrations use Neon's direct (unpooled) endpoint; the seed is idempotent (adds nothing on re-runs).
# If the database can't be reached, the app still starts and serves data/demo_snapshot.json for the main screens.
set -e
if [ -n "$DATABASE_URL" ]; then
  if python -m alembic upgrade head; then
    python -m finn.seed || echo "FINN seed failed. See the error above."
  else
    echo "FINN schema upgrade failed. See the error above."
  fi
fi
exec python -m uvicorn api:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers
