FROM python:3.12-slim

# Tesseract OCR engine + Hindi/Bengali language packs. Without this the
# pipeline returns 502 on every upload (pytesseract alone is not enough).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        tesseract-ocr-hin \
        tesseract-ocr-ben \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY api ./api
COPY app ./app

# Run as a non-root user; /app/data holds the SQLite DB + documents volume.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000
# Render/most PaaS inject $PORT; default 8000 for local compose.
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
