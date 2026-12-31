# Türkiye Data Gateway

A single, cached REST API for Türkiye's scattered open data: earthquakes, exchange rates and Istanbul air quality, with fuel prices and nationwide air quality to follow.

Sources are slow, rate-limited and published in different formats. The gateway collects them on a schedule, normalises them into PostgreSQL, keeps their history and serves them through a multi-layer cache.

> Status: early development. See [docs/SOURCES.md](docs/SOURCES.md) for the data source survey.

## Architecture

```
client ──► Nginx (TLS, rate limit, 2 s micro-cache)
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

Database migrations run automatically (`migrate` service) before the API and workers start.

## API

| Endpoint | Description |
|---|---|
| `GET /v1/quakes` | Earthquakes in a time window, newest first. Filters: `since`, `until`, `min_mag`, `max_mag`, `bbox=min_lon,min_lat,max_lon,max_lat`, `source`; paging with `limit` (≤ 500) and `offset`. Default window: last 7 days. |
| `GET /v1/quakes/near` | Earthquakes within `radius_km` (≤ 500) of `lat`,`lon`, with `distance_km`. Default window: last 30 days. |
| `GET /v1/quakes/{id}` | One earthquake. |
| `GET /v1/fx/rates` | The TCMB bulletin in effect on `date` (default today; weekends and holidays fall back to the last bulletin). Optional `codes=USD,EUR`. |
| `GET /v1/fx/{code}/history` | Daily rates of one currency between `since` and `until`, oldest first. Default: last 90 days; at most 10 years. |
| `GET /v1/air/stations` | Istanbul air quality stations, each with its latest reading (null if the station has not reported for 6 hours). |
| `GET /v1/air/stations/near` | Closest stations to `lat`,`lon` within `radius_km` (≤ 100), with `distance_km`. |
| `GET /v1/air/stations/{id}/readings` | Hourly readings of a station between `since` and `until`, oldest first. Default: last 24 hours; at most 31 days. |
| `GET /v1/meta/sources` | Every upstream source with attribution and health: `ok`, `degraded`, `stale`, `circuit_open`, `never_run`. |

All timestamps are UTC (ISO 8601). Exchange rates are decimal strings (TRY per `unit`; JPY is quoted per 100) so no precision is lost to floating point.

```bash
curl "http://localhost:8080/v1/quakes?min_mag=4&bbox=25.5,35.8,44.8,42.1"
curl "http://localhost:8080/v1/quakes/near?lat=38.42&lon=27.14&radius_km=100"
curl "http://localhost:8080/v1/fx/rates?codes=USD,EUR"
curl "http://localhost:8080/v1/fx/eur/history?since=2026-01-01"
curl "http://localhost:8080/v1/air/stations/near?lat=41.0082&lon=28.9784"
```

Air quality readings carry PM10, SO2, O3, NO2 and CO concentrations, the AQI, the dominant pollutant and a `category` derived from the national index bands (`good`, `moderate`, `unhealthy_for_sensitive`, `unhealthy`, `very_unhealthy`, `hazardous`).

To load past exchange rates from the TCMB archive (weekdays only, one request every 0.5 s):

```bash
docker compose exec worker python -m app.ingest.backfill tcmb --days 365
```

## Caching

Three layers, each with a job:

| Layer | Where | What it does |
|---|---|---|
| L1 micro-cache | nginx | Keeps public `/v1/` responses for 2 s with request coalescing (`proxy_cache_lock`), so a burst of identical requests reaches the API once. Requests carrying `Authorization` or `X-API-Key` bypass it. Header: `X-Micro-Cache`. |
| L2 response cache | Redis | The real cache, described below. Header: `X-Cache` (`HIT`, `MISS`, `STALE`, `BYPASS`). |
| Client | HTTP | `ETag` on every response, `304 Not Modified` for `If-None-Match`, and `Cache-Control: max-age, stale-while-revalidate`. |

The Redis layer:

- **Event-driven invalidation.** Keys carry a per-namespace version. When ingestion changes rows it increments the version, so every older entry stops being read immediately and expires on its own; nothing has to be found and deleted. A new earthquake is visible on the next request, not after a TTL.
- **Stampede protection.** On a miss one request takes a short Redis lock and queries the database; concurrent requests for the same key wait for its result. Tested with 50 threads against a real Redis: one database query.
- **Stale-while-revalidate.** After 30 s an entry is served stale for up to 5 minutes while a single background task refreshes it, so no client waits on a refresh. A failed refresh keeps the stale entry.
- **Normalised keys.** Keys are built from validated parameters, not the raw query string: unknown parameters, parameter order and spellings such as `3` vs `3.0` or `Z` vs `+03:00` map to the same entry. Clients cannot flood the cache with variants or plant entries for other requests (cache poisoning).
- **Fail-open.** With Redis down, requests are served from the database (`X-Cache: BYPASS`). Errors are never cached.

## Ingestion

Each source is an adapter with three steps: fetch, parse, store. Celery beat schedules them; a Redis lock keeps one run per source at a time.

- **Untrusted upstream data (OWASP API10).** Responses are size-capped, redirects are not followed, XML is parsed with defusedxml (no external entities or entity expansion), and every record is validated with Pydantic. Invalid records are dropped and counted; a malformed response never touches stored data.
- **Retries.** Timeouts, connection errors, 429 and 5xx are retried with exponential backoff and jitter; other errors are not.
- **Circuit breaker.** After 3 consecutive failures a source is skipped for 5 minutes, then retried; each failed trial doubles the pause, up to 2 hours. State lives in PostgreSQL, so every worker sees it.
- **Partial failure.** Sources that need several requests (İBB: one per station) store what succeeded and count the rest; a run fails only if every request fails, or if the source answers but no reading has values, so a silent outage still shows up in source health.
- **Time zones.** Every timestamp is stored and returned in UTC. Sources that publish local time (İBB, Kandilli) are converted from Europe/Istanbul.
- **Idempotent upserts.** Events are keyed by `(source, source_event_id)`. Unchanged rows are not rewritten, so a run reports only real inserts and updates.

## Development

```bash
cd backend
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest                                          # unit tests; integration tests skip
docker compose --profile test run --rm tests    # everything, against PostGIS
```

Integration tests use a separate `gateway_test` database on the same server and run in CI against a PostGIS service container.

## Roadmap

1. Project skeleton ✅
2. Earthquakes from AFAD ✅ (Kandilli as a second source, with cross-source deduplication, follows)
3. Cache layer: event-driven invalidation, stampede protection, stale-while-revalidate, normalised cache keys ✅
4. TCMB exchange rates ✅ and İBB air quality ✅
5. Users, API keys, quotas
6. Responsive web dashboard
7. Load tests: no cache vs. Redis vs. Redis + Nginx
8. OWASP API Top 10 security testing and report
9. Fuel prices, nationwide air quality
10. Production deployment

## Data sources and attribution

Exchange rates: Türkiye Cumhuriyet Merkez Bankası (TCMB). Earthquake data: AFAD and Boğaziçi University Kandilli Observatory (KRDAE). Air quality: İstanbul Büyükşehir Belediyesi (İBB) Açık Veri Portalı. Each source keeps its own terms; see [docs/SOURCES.md](docs/SOURCES.md).
