# syntax=docker/dockerfile:1

# ---- Stage 1: build the React SPA ------------------------------------------ #
FROM node:22-alpine AS webbuild
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci
COPY apps/web/ ./
RUN npm run build

# ---- Stage 2: Django app ---------------------------------------------------- #
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings.prod

# WeasyPrint runtime libs (pango/cairo) + curl for container healthchecks
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangocairo-1.0-0 libcairo2 libgdk-pixbuf-2.0-0 \
        shared-mime-info curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements/ requirements/
RUN pip install --no-cache-dir -r requirements/prod.txt

COPY . .
COPY --from=webbuild /web/dist apps/web/dist

# Entrypoint script needs to be executable
RUN chmod +x docker/web-entrypoint.sh

RUN SECRET_KEY=build-placeholder python manage.py collectstatic --noinput

ENTRYPOINT ["/app/docker/web-entrypoint.sh"]

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD curl -fsS http://localhost:8000/api/health/ || exit 1
