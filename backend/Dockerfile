FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Exact versions with their SHA-256 hashes (backend/lock.sh): pip refuses any package,
# direct or transitive, that is not in the lock file or does not match its hash.
COPY requirements.lock requirements-dev.lock ./
RUN pip install --require-hashes --no-deps -r requirements.lock

# The containers do not run as root.
RUN useradd --create-home --uid 10001 appuser

# Test image: dev dependencies, source mounted or copied in.
FROM base AS dev
RUN pip install --require-hashes --no-deps -r requirements-dev.lock
COPY . .
USER appuser

# Runtime image (default target).
FROM base AS runtime
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER appuser
EXPOSE 8000
