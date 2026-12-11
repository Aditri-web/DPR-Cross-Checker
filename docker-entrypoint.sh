#!/bin/sh
set -e

# Ensure the SQLite database's parent directory exists (e.g. /tmp on Render free tier).
DB_DIR="$(dirname "${DPR_DB_PATH:-/tmp/dpr.db}")"
mkdir -p "$DB_DIR"

# Start uvicorn; Render injects $PORT at runtime.
exec uvicorn backend.api.main:app --host 0.0.0.0 --port "${PORT:-8000}" "$@"
