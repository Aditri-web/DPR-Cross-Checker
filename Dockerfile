# =====================================================================
# DPR Cross-Checker — multi-stage Dockerfile
# Stage 1: Build the React frontend (Node)
# Stage 2: Python 3.13 slim runtime serving FastAPI + static frontend
# =====================================================================

# ----------------------------------------------------------------
# Stage 1: Frontend build
# ----------------------------------------------------------------
FROM node:20-alpine AS frontend
WORKDIR /app/frontend

# Install dependencies with npm ci for reproducible, clean installs.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

# Copy source and build for production.
COPY frontend/ .
RUN npm run build

# ----------------------------------------------------------------
# Stage 2: Python runtime
# ----------------------------------------------------------------
FROM python:3.13-slim AS runtime

WORKDIR /app

# Non-interactive, unbuffered Python for container logs.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Default SQLite database path (Railway persistent volume at /data).
    DPR_DB_PATH=/data/dpr.db \
    # Default port; Railway injects $PORT at runtime.
    PORT=8000

# System dependencies required by PyMuPDF (fitz) at runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libglib2.0-0 \
        libfontconfig1 \
        libfreetype6 \
        libx11-6 \
        libxext6 \
        libxrender1 \
    && rm -rf /var/lib/apt/lists/*

# Python dependencies.
COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Backend application code.
COPY backend/ ./backend/

# Built React frontend from the Node stage.
COPY --from=frontend /app/frontend/dist ./frontend/dist/

# Ensure the data directory for SQLite exists.
RUN mkdir -p /data

# Entrypoint script creates the SQLite parent dir, then starts uvicorn.
COPY docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# Expose the application port.
EXPOSE 8000

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "backend.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
