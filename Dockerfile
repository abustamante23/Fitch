FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./backend/
COPY alembic/ ./alembic/
COPY alembic.ini .

# Run as an unprivileged user. The app only reads its code; it needs no write access to /app.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app

# Mount point for the image_data volume (compose.yaml). Docker copies this directory's owner
# into a new, empty named volume, so the non-root app user can write uploaded images there.
ENV IMAGE_STORAGE_DIR=/data/images
RUN mkdir -p /data/images && chown app /data/images && chmod 750 /data/images
USER app

EXPOSE 8000

# The API only serves requests. Migrations are a separate, explicit deploy step (see README "Run with Docker Compose").
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
