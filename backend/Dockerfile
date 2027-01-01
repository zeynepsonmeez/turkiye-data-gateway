FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS base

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
# Nothing is installed at run time, so pip goes; with it go the libraries it vendors
# (urllib3, msgpack, …), which scanners rightly count as installed code.
RUN pip uninstall --yes pip
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER appuser
EXPOSE 8000
