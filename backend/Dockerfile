FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml ./
# setuptools from the base image can lag behind security fixes; upgrade it with pip.
RUN pip install --upgrade pip setuptools && pip install .

# The containers do not run as root.
RUN useradd --create-home --uid 10001 appuser

# Test image: dev dependencies, source mounted or copied in.
FROM base AS dev
RUN pip install ".[dev]"
COPY . .
USER appuser

# Runtime image (default target).
FROM base AS runtime
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER appuser
EXPOSE 8000
