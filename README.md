# Türkiye Data Gateway

A single, cached REST API for Türkiye's scattered open data: earthquakes, exchange rates and Istanbul air quality, with fuel prices and nationwide air quality to follow.

Sources are slow, rate-limited and published in different formats. The gateway collects them on a schedule, normalises them into PostgreSQL, keeps their history and serves them through a multi-layer cache.

> Status: early development. See [docs/SOURCES.md](docs/SOURCES.md) for the data source survey.

## Architecture

```
client ──► Nginx (TLS, rate limit, micro-cache)
              │
              ▼
           FastAPI ──► Redis (response cache, rate limits, locks)
              │
              ▼
       PostgreSQL + PostGIS ◄── Celery ingestors ◄── AFAD · Kandilli · TCMB · İBB
```

Only Nginx is exposed; every other service stays on the internal Docker network.

## Running locally

Requires Docker with Compose.

```bash
cp .env.example .env   # then change the passwords
docker compose up -d --build
curl http://localhost:8080/health/ready
```

API docs: http://localhost:8080/docs

## Development

```bash
cd backend
pip install -e ".[dev]"
ruff check .
pytest
```

## Roadmap

1. Project skeleton ✅
2. First adapter: earthquakes (AFAD, Kandilli)
3. Cache layer: event-driven invalidation, stampede protection, stale-while-revalidate, normalised cache keys
4. TCMB exchange rates and İBB air quality
5. Users, API keys, quotas
6. Responsive web dashboard
7. Load tests: no cache vs. Redis vs. Redis + Nginx
8. OWASP API Top 10 security testing and report
9. Fuel prices, nationwide air quality
10. Production deployment

## Data sources and attribution

Earthquake data: AFAD and Boğaziçi University Kandilli Observatory (KRDAE). Exchange rates: Central Bank of the Republic of Türkiye. Air quality: Istanbul Metropolitan Municipality Open Data. Each source keeps its own terms; see [docs/SOURCES.md](docs/SOURCES.md).
