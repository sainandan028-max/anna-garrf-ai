# Lean Anna GARRF AI Hosted Image (Render / Docker / Cloudflare Containers)
# Excludes local PyTorch / Transformers / 9B weights so image stays lightweight.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEPLOYMENT_PROFILE=cloud_hosted \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    RATE_LIMIT_RPM=120 \
    SESSION_TTL_SECONDS=3600

WORKDIR /app

COPY requirements-cloud.txt .
RUN pip install --no-cache-dir -r requirements-cloud.txt

COPY backend ./backend
COPY frontend ./frontend
COPY assets ./assets

# Create non-root user for runtime safety
RUN useradd --create-home --shell /bin/bash appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os, urllib.request; port = os.environ.get('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=3)" || exit 1

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]