# syntax=docker/dockerfile:1

# ---- Frontend build -------------------------------------------------------
# Static assets are platform independent: build them natively even for multi-arch images.
FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Same-origin API: the backend serves the built frontend.
ENV VITE_API_BASE_URL=/api
RUN npm run build

# ---- Runtime ----------------------------------------------------------------
FROM python:3.12-slim AS runtime

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY backend/ backend/
COPY --from=frontend /app/frontend/dist /app/static

RUN useradd --system --uid 10001 --home /app app \
    && mkdir -p /data/temp \
    && chown -R app /data

ENV STATIC_DIR=/app/static \
    TEMP_DIR=/data/temp \
    CORS_ORIGINS= \
    HOST=0.0.0.0 \
    PORT=8000

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# Single worker on purpose: job state lives in process memory.
CMD ["sh", "-c", "exec python -m uvicorn backend.main:app --host \"$HOST\" --port \"$PORT\" --proxy-headers --forwarded-allow-ips='*' --workers 1"]
