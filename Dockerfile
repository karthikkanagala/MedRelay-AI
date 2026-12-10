# Stage 1: Build production React frontend with relative same-origin /api paths
FROM node:20-bookworm-slim AS frontend-builder

WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY frontend/ ./
RUN npm run build

# Stage 2: Lightweight Python runtime with pre-generated seed data, SQLite DB, and trained model
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MALLOC_ARENA_MAX=2 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    NUMEXPR_NUM_THREADS=1 \
    VECLIB_MAXIMUM_THREADS=1 \
    MEDRELAY_ML_N_JOBS=1 \
    MEDRELAY_SIMULATION_DATE=2026-12-08 \
    MEDRELAY_DATABASE_URL=sqlite:///./artifacts/medrelay.db \
    MEDRELAY_SEED_DIR=./data/seed \
    MEDRELAY_ARTIFACTS_DIR=./artifacts

# System OpenMP runtime required by XGBoost, lightweight Tesseract OCR for offline SmartImport, and TLS roots
RUN apt-get update && \
    apt-get install -y --no-install-recommends libgomp1 tesseract-ocr tesseract-ocr-script-latn ca-certificates && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r backend/requirements.txt

COPY backend ./backend
COPY scripts/generate_dataset.py scripts/bootstrap.py ./scripts/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

# Pre-build synthetic seed CSVs, SQLite DB, XGBoost model, forecasts, and procurement advice
# in build-time prep mode so production runtime secrets are never baked into image layers.
RUN MEDRELAY_ENV=development python scripts/generate_dataset.py --output data/seed && \
    MEDRELAY_ENV=development python scripts/bootstrap.py && \
    find /app -type d -name __pycache__ -exec rm -rf {} + && \
    rm -rf /tmp/* /var/tmp/* && \
    useradd --create-home --shell /bin/bash appuser && \
    chown -R appuser:appuser /app/artifacts /app/data

# Runtime defaults for Cloud Run (MEDRELAY_JWT_SECRET must be supplied at container runtime).
ENV MEDRELAY_ENV=production \
    MEDRELAY_DEMO_MODE_ENABLED=true \
    MEDRELAY_ADMIN_MAINTENANCE_ENABLED=false \
    MEDRELAY_RATE_LIMIT_ENABLED=true \
    PORT=8080

USER appuser

EXPOSE 8080

CMD ["sh", "-c", "exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --no-access-log"]
