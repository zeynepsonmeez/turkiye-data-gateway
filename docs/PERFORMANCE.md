# Performance

Measured 2026-12-31 with Locust against 2 API processes: 50 concurrent clients sending requests back to back for 60s per scenario, after a 15 s warm-up. The workload mixes the requests the web app makes (latest and filtered earthquakes, radius searches, exchange rates and history, air quality stations).

With both cache layers, the stack served **17.0×** the requests per second of the uncached API, and its 95th-percentile latency was **23.0×** lower.

![Latency and throughput per scenario](images/loadtest.svg)

| Scenario | Path | Requests | Failures | p50 | p95 | p99 | Requests/s | Redis hits | nginx hits |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| No cache | API directly, Redis response cache off | 9,205 | 0 | 320 ms | 460 ms | 550 ms | 153 | — | — |
| Redis | API directly, Redis response cache on | 27,233 | 0 | 100 ms | 160 ms | 240 ms | 454 | 100.0 % | — |
| Redis + nginx | Through nginx, 2 s micro-cache in front | 156,488 | 0 | 9 ms | 20 ms | 31 ms | 2,607 | 100.0 % | 100.0 % |

## Service time (one client)

With a single client no request waits behind another, so this is the time the stack itself needs per request. Under load, the numbers above add the time spent queueing.

| Scenario | p50 | p95 | p99 |
|---|---:|---:|---:|
| No cache | 6 ms | 12 ms | 17 ms |
| Redis | 3 ms | 10 ms | 15 ms |
| Redis + nginx | 1 ms | 1 ms | 2 ms |

## Per endpoint (p95)

| Endpoint | No cache | Redis | Redis + nginx |
|---|---:|---:|---:|
| `/v1/air/stations` | 460 ms | 170 ms | 20 ms |
| `/v1/air/stations/near` | 500 ms | 160 ms | 19 ms |
| `/v1/fx/rates` | 460 ms | 160 ms | 20 ms |
| `/v1/fx/{code}/history` | 440 ms | 160 ms | 20 ms |
| `/v1/quakes` | 460 ms | 160 ms | 21 ms |
| `/v1/quakes/near` | 460 ms | 170 ms | 20 ms |
| `/v1/quakes?min_mag` | 440 ms | 160 ms | 20 ms |

## How to read this

- *Redis hits* counts `X-Cache: HIT` and `STALE` responses; *nginx hits* counts `X-Micro-Cache: HIT`, `STALE` and `UPDATING`. A request answered by nginx never reaches the API, so its Redis status is the one nginx stored.
- Ingestion kept running during the test, so caches were invalidated whenever new earthquakes or readings arrived, as in production.
- Rate limits were lifted for the load generator; that is the only difference from the production configuration (see `docker-compose.loadtest.yml`).
- Machine: Docker on Linux 6.18.33.2-microsoft-standard-WSL2, 28 CPUs visible to the containers, 2 API processes (`API_WORKERS`). Absolute numbers depend on the machine; the ratios between scenarios are the point.

Reproduce with `loadtest/run.sh` (`USERS=100 DURATION=120s loadtest/run.sh` for a longer run).
