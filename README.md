# Türkiye Data Gateway

[![CI](https://github.com/zeynepsonmeez/turkiye-data-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/zeynepsonmeez/turkiye-data-gateway/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776ab)
![FastAPI](https://img.shields.io/badge/FastAPI-0.170-009688)
![React 19](https://img.shields.io/badge/React-19-61dafb)

**One cached REST API for Türkiye's scattered open data: earthquakes from AFAD, exchange rates from the Central Bank (TCMB) and Istanbul's air quality from İBB. It comes with a web app that works on a phone.**

The official sources are slow, rate-limited and each speaks its own format (JSON, XML, a WKT-in-JSON hybrid). The gateway collects them on a schedule, validates and normalises every record into PostgreSQL/PostGIS, keeps the history, and serves it through three cache layers, with API keys, quotas and an OpenAPI reference.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/overview-desktop-dark.png">
  <img alt="The overview page: latest earthquakes, exchange rates, Istanbul air quality and source health" src="docs/screenshots/en/overview-desktop-light.png">
</picture>

## Highlights

- **16× the throughput, 22× lower p95 latency** with the Redis cache and the nginx micro-cache, measured with Locust against the uncached API in three rounds ([PERFORMANCE.md](docs/PERFORMANCE.md)).
- **A cache that does not serve old data as current.** Ingestion invalidates by versioned namespaces, concurrent misses share one query (stampede lock), and expired entries are served while a single background refresh runs.
- **Security and reliability reviewed in four rounds:** 31 findings, all fixed with regression tests or repeatable checks; signed-in OWASP ZAP and sqlmap scans; OWASP API Top 10 (2023) and Top 10 (2025) mapped; evidence in the repository ([SECURITY.md](docs/SECURITY.md)).
- **Least privilege throughout.** Non-root containers, a database role that can change rows but not the schema, quotas per account, and nginx that answers only its own host name.
- **One-command deployment** with HTTPS from Let's Encrypt, for a domain or just an IP address, plus backups, restore and smoke tests. Rehearsed on a clean Ubuntu 24.04, with certificates from Let's Encrypt's test CA; the production server follows at delivery ([DEPLOY.md](docs/DEPLOY.md)).
- **331 backend and 54 frontend tests** (as pytest and Vitest count them, each case of a parameterised test included), and CI that scans every deployed image and fails on a critical vulnerability.

## Contents

[What it serves](#what-it-serves) · [Architecture](#architecture) · [Quick start](#quick-start) · [API](#api) · [Design decisions](#design-decisions) · [Performance](#performance) · [Security](#security) · [Web app](#web-app) · [Running on a server](#running-on-a-server) · [Development](#development) · [Project structure](#project-structure) · [Roadmap](#roadmap) · [AI Assistance](#ai-assistance) · [Data sources](#data-sources-and-attribution)

## What it serves

| Dataset | Source | Collected | Endpoints |
|---|---|---|---|
| Earthquakes in and around Türkiye | AFAD | every minute | `/v1/quakes`, `/v1/quakes/near`, `/v1/quakes/{id}` |
| Exchange rates, daily bulletin with a year of history | TCMB | every 30 minutes | `/v1/fx/rates`, `/v1/fx/{code}/history` |
| Istanbul air quality stations and hourly readings | İBB Open Data | every hour | `/v1/air/stations`, `/v1/air/stations/near`, `/v1/air/stations/{id}/readings` |
| Health of every source | the gateway itself | live | `/v1/meta/sources` |

Timestamps are UTC (ISO 8601). Exchange rates are decimal strings, so no precision is lost to floating point. Radius searches use PostGIS.

## Architecture

```mermaid
flowchart LR
    client(["Browser or API client"])
    subgraph edge ["Exposed"]
        nginx["nginx<br/>TLS · per-IP limits<br/>2 s micro-cache · web app"]
    end
    subgraph internal ["Internal Docker network"]
        api["FastAPI<br/>keys · sessions · quotas"]
        cache[("redis-cache<br/>response entries")]
        state[("redis<br/>counters · versions · queue")]
        db[("PostgreSQL + PostGIS")]
        workers["Celery beat + worker<br/>ingestion adapters"]
    end
    sources(["AFAD · TCMB · İBB"])

    client -- HTTPS --> nginx --> api
    api --> cache
    api --> state
    api --> db
    workers --> db
    workers --> state
    workers -- scheduled --> sources
```

- **nginx** terminates TLS, serves the built web app, applies coarse per-IP limits and keeps public API answers for 2 seconds.
- **FastAPI** handles authentication, quotas and the Redis response cache. Every error is an RFC 9457 problem.
- **Celery** runs one adapter per source. Each adapter fetches, parses and stores its data, behind retries and a circuit breaker.
- **Only nginx is exposed.** Everything else stays on the internal network.

The internals are described in [ARCHITECTURE.md](docs/ARCHITECTURE.md): the cache layers, ingestion, accounts and limits, and the web app.

## Quick start

Requires Docker with Compose, and nothing else: the web app is built inside the nginx image.

```bash
git clone https://github.com/zeynepsonmeez/turkiye-data-gateway.git
cd turkiye-data-gateway
cp .env.example .env        # then change the passwords
docker compose up -d --build
```

| | |
|---|---|
| Web app | http://localhost:8080 |
| API reference (Swagger UI) | http://localhost:8080/docs |
| Readiness | http://localhost:8080/health/ready |

Migrations run before the API starts. Earthquakes and air quality arrive within minutes. To load a year of exchange rates at once:

```bash
docker compose exec worker python -m app.ingest.backfill tcmb --days 365
```

## API

The data endpoints work without an account. An API key raises the limits.

```bash
curl "http://localhost:8080/v1/quakes?min_mag=4&bbox=25.5,35.8,44.8,42.1"
curl "http://localhost:8080/v1/quakes/near?lat=38.42&lon=27.14&radius_km=100"
curl "http://localhost:8080/v1/fx/rates?codes=USD,EUR"
curl "http://localhost:8080/v1/fx/eur/history?since=2026-01-01"
curl "http://localhost:8080/v1/air/stations/near?lat=41.0082&lon=28.9784"
```

A real answer to `GET /v1/quakes?limit=1&min_mag=2`:

```json
{
  "items": [
    {
      "id": 137592,
      "source": "afad",
      "occurred_at": "2027-01-01T19:21:48Z",
      "magnitude": 2.1,
      "magnitude_type": "ML",
      "depth_km": 7.0,
      "latitude": 38.90617,
      "longitude": 43.69233,
      "location": "Muradiye (Van)",
      "province": "Van",
      "district": "Muradiye"
    }
  ],
  "limit": 1,
  "offset": 0,
  "next_offset": 1
}
```

`id` is the gateway's own; `source` says where the record came from. Times are UTC. Lists are paged with `limit` and `offset`; `next_offset` is `null` once a page comes back with fewer than `limit` items. The response came with `ETag`, `Cache-Control: public, max-age=30, stale-while-revalidate=300` and `X-Cache: MISS`.

| Caller | Limit |
|---|---|
| Anonymous | 60 requests per minute per IP (IPv6: per /64) |
| API key | 600 per minute and 10,000 per day, per account, shared by its keys |
| Login and registration | 10 per minute per IP (30 in nginx) |
| Account endpoints | 60 per minute per IP |

Responses carry `ETag` and `Cache-Control`, and answer `If-None-Match` with `304`. They also carry the IETF `RateLimit-*` headers; a refusal is `429` with `Retry-After`.

To get a key, register, sign in and create one. It is shown once:

```bash
curl -X POST localhost:8080/v1/auth/register -H 'Content-Type: application/json' \
     -d '{"email": "you@example.com", "password": "a long passphrase you remember"}'
curl -X POST localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
     -d '{"email": "you@example.com", "password": "a long passphrase you remember"}'
curl -X POST localhost:8080/v1/me/keys -H "Authorization: Bearer tdgs_…" \
     -H 'Content-Type: application/json' -d '{"name": "laptop"}'
curl localhost:8080/v1/quakes -H "X-API-Key: tdg_…"
```

Every endpoint, parameter and error response is in the OpenAPI schema at `/docs`.

## Design decisions

| Decision | Why |
|---|---|
| **Three cache layers:** nginx micro-cache (2 s), Redis response cache, HTTP `ETag` | Each absorbs a different load: a burst of identical requests, repeated queries, and clients that already have the data. |
| **Invalidation by versioned namespaces** | An ingestion run that changes rows bumps one counter. Every older entry stops being read at once; nothing has to be found and deleted. |
| **Cache keys from validated parameters,** not the raw query string | Parameter order, junk parameters and spellings like `3` and `3.0` map to one entry, so the cache can be neither flooded nor poisoned. |
| **Two Redis instances** with different eviction policies | Cache entries may be evicted. Counters, cache versions and the task queue must not be: a lost version would serve old entries as current. |
| **Sliding-window rate limits** | A fixed window allows a double burst across its boundary; a sliding window does not. |
| **Opaque session tokens, not JWTs** | Sessions are checked on every request anyway. An opaque token can be revoked at once, and there is no key management or `alg` confusion. |
| **Argon2id and hashed tokens** | Passwords use a memory-hard hash. Tokens and API keys are stored only as SHA-256 and compared in constant time. |
| **Races closed in the database** (atomic `UPDATE`, `SELECT … FOR UPDATE`) | Lockouts and key caps must hold under parallel requests, which the tests check. |
| **Adapters with a circuit breaker** | One failing source stays isolated. Its state lives in PostgreSQL, so every worker sees it. |
| **Same origin for the app and the API** | The browser never makes a cross-origin call, so there is no CORS configuration to get wrong, and the CSP can be strict. |
| **Hand-drawn SVG charts** instead of a chart library | A smaller bundle and full control over accessibility: keyboard navigation and a data table for screen readers. |

## Performance

Locust, 50 concurrent clients, 2 API processes, with the mix of requests the web app makes, in three rounds; the figures are from the round with the median throughput ([details, method and the spread between rounds](docs/PERFORMANCE.md)):

![Latency and throughput per scenario](docs/images/loadtest.svg)

| Scenario | p50 | p95 | Requests/s |
|---|---:|---:|---:|
| No cache | 370 ms | 550 ms | 131 |
| Redis response cache | 120 ms | 230 ms | 369 |
| Redis + nginx micro-cache | 11 ms | 25 ms | 2,142 |

No request failed in any scenario. Across the three rounds the standard deviation of throughput stayed within 20 % of the mean (9 % with a cache), and the ratios held. In an earlier run with one API process instead of two, Redis's gain fell from 3× to 1.7×: the bottleneck was the Python process, not the database. That is why `API_WORKERS` is a setting.

## Security

The assessment is in [docs/SECURITY.md](docs/SECURITY.md), with the raw, redacted evidence in [docs/security-evidence/](docs/security-evidence/). In short:

| Check | Result |
|---|---|
| Findings | 31: 3 high, 6 medium, 20 low, 2 informational; all fixed, each with a regression test or a repeatable check |
| OWASP ZAP, anonymous and signed in | no High or Medium alerts |
| sqlmap, 24 parameters in 7 endpoints | none injectable |
| Trivy, all five images | no fixable high or critical vulnerability, no exceptions |
| Bandit, pip-audit, npm audit, Gitleaks | clean |
| Attack scenarios (quota reset, cache fragmentation, memory pressure, login timing, example secrets) | 5 of 5 pass |

```bash
security/run.sh          # every scan, at pinned tool versions (about 20 minutes)
security/scenarios.sh    # the attack scenarios (about 10 minutes)
```

What was verified, and on which version:

| Check | Version | Evidence |
|---|---|---|
| Unit and integration tests, image scans (Trivy), static checks | every push, on every commit | GitHub Actions |
| Scans: ZAP, sqlmap, Trivy, Gitleaks, Bandit, pip-audit, npm audit, BOLA check | `27b7bf5` | [SUMMARY.md](docs/security-evidence/SUMMARY.md) |
| Attack scenarios | `392e848` | [scenarios.txt](docs/security-evidence/scenarios.txt) |
| Deployment rehearsal on a clean Ubuntu 24.04 | `b337dc1` | [DEPLOY.md](docs/DEPLOY.md) |
| Load test, three rounds | 1 January 2027 | [PERFORMANCE.md](docs/PERFORMANCE.md) |
| Accessibility audit (axe-core, WCAG 2.1 AA) and keyboard check | `a9140e4` | [docs/accessibility/](docs/accessibility/) |

The commits after the scans changed the example-password check (S-31), pinned the base images to digests (S-32) and edited documentation; CI ran the full test suite and the image scans on each of them.

## Web app

React, TypeScript and Vite. It has maps (MapLibre with OpenFreeMap tiles, no API key), history charts, source health, and a page to create API keys. It comes in Turkish and English, with light and dark themes. It works from 360 px wide, and the CSP allows no inline scripts.

<table>
  <tr>
    <td><img alt="Earthquakes on a phone" src="docs/screenshots/en/quakes-phone-light.png" width="240"></td>
    <td><img alt="Exchange rates on a phone" src="docs/screenshots/en/fx-phone-dark.png" width="240"></td>
    <td><img alt="Air quality on a phone" src="docs/screenshots/en/air-phone-light.png" width="240"></td>
  </tr>
</table>

`tools/ui_check.py` opens every page in Chromium at 360 and 1280 px, in both themes. It fails on horizontal scrolling or any console error, and saves the screenshots in [docs/screenshots/](docs/screenshots/). It also runs axe-core against WCAG 2.1 A and AA on each of those 24 views and fails on a serious or critical violation (none remain; results in [docs/accessibility/](docs/accessibility/)), and checks that the first Tab reaches the skip link.

## Running on a server

One command on a fresh Ubuntu or Debian server installs Docker, generates the secrets, gets a certificate, starts everything, loads a year of exchange rates, schedules nightly backups and checks the result:

```bash
sudo ./deploy/install.sh --domain gateway.example.edu.tr --email you@example.com
sudo ./deploy/install.sh --ip 203.0.113.7    # no domain: a certificate for the IP address
```

Rerunning it updates the installation after a backup. Requirements, TLS modes, backups, restore and troubleshooting are in [docs/DEPLOY.md](docs/DEPLOY.md).

## Development

```bash
docker compose --profile test run --rm tests    # all backend tests, against PostGIS and Redis

cd backend
pip install --require-hashes -r requirements-dev.lock   # Linux; elsewhere: pip install -e ".[dev]"
ruff check . && ruff format --check . && pytest         # integration tests skip without a database

cd frontend
npm ci && npm run dev      # http://localhost:5173, proxies the API on :8080
npm run lint && npm run typecheck && npm test
```

On every push, CI runs four jobs:

- **backend:** Ruff and pytest against PostGIS.
- **frontend:** lint, type check, tests and build.
- **images:** builds every image, checks the nginx configuration and the production compose file, and runs Trivy.
- **security:** Gitleaks over the whole history, ShellCheck, Bandit, pip-audit, npm audit, and a check that the lock files match `pyproject.toml`.

Python dependencies install from hash-pinned lock files; `backend/lock.sh` regenerates them.

## Project structure

```
backend/app/
  api/          HTTP endpoints: quakes, fx, air, meta, auth, me
  auth/         passwords, tokens, rate limiter, dependencies
  caching/      response cache, cache keys, ETag handling
  ingest/       scheduler tasks, HTTP client, circuit breaker, adapters/ (afad, tcmb, ibb_air)
backend/alembic/   database migrations
frontend/src/   pages, components (map, chart), API client, translations
nginx/          configuration, TLS and security header snippets, entrypoint
deploy/         install, smoke test, backup and restore scripts
security/       scan and attack scenario scripts
loadtest/       Locust scenarios
tools/          browser check: layout, console errors, accessibility (axe-core), keyboard
docs/           architecture, deployment, performance, security, data sources, accessibility results
```

## Roadmap

Done: ingestion from AFAD, TCMB and İBB; the cache layers; accounts, keys and quotas; the web app; an accessibility audit (WCAG 2.1 AA); load tests; four review rounds; deployment.

Planned:

- **Nationwide air quality** from Open-Meteo. This is model data, not measurements, and will be labelled as such.
- **Kandilli** as a second earthquake source, with cross-source de-duplication.
- **A GraphQL endpoint** for combined queries, with depth and cost limits and persisted queries.
- **Fuel prices,** once an official, documented source exists. The only one found so far is an undocumented company endpoint ([SOURCES.md](docs/SOURCES.md)).
- **Earthquake alerts** by webhook, multi-factor authentication, and a security audit log.

## AI Assistance

Claude Opus 5.5 (Anthropic) was used throughout this project as a coding and writing assistant. It wrote most of the code and suggested several of the checks; I set the requirements and scope, decided on each design choice, ran the tests, scans and deployment, and checked every result. I take responsibility for all content in this repository.

## Data sources and attribution

Earthquakes: AFAD. Exchange rates: Türkiye Cumhuriyet Merkez Bankası (TCMB). Air quality: İstanbul Büyükşehir Belediyesi (İBB) Açık Veri Portalı. Maps: © OpenStreetMap contributors, OpenFreeMap. Each source keeps its own terms; see [docs/SOURCES.md](docs/SOURCES.md).

## License

[MIT](LICENSE) © 2026 Zeynep Sönmez
