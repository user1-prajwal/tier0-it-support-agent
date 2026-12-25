FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/srv

WORKDIR /srv

# Dependencies first: this layer is reused until requirements.lock changes.
COPY requirements.lock .
RUN pip install -r requirements.lock

COPY alembic.ini .
COPY app ./app
COPY static ./static
COPY migrations ./migrations

RUN useradd --system --uid 10001 appuser \
    && mkdir -p /srv/.cache/fastembed \
    && chown -R appuser /srv/.cache
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]