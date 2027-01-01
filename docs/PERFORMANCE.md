# Performance

Measured 2027-01-01 with Locust against 2 API processes: 50 concurrent clients sending requests back to back for 60s per scenario, after a 15 s warm-up, in 3 rounds. Each figure below is from the round with the median throughput; the spread between rounds is in the last table. The workload mixes the requests the web app makes (latest and filtered earthquakes, radius searches, exchange rates and history, air quality stations).

With both cache layers, the stack served **16.4×** the requests per second of the uncached API, and its 95th-percentile latency was **22.0×** lower.

![Latency and throughput per scenario](images/loadtest.svg)

| Scenario | Path | Requests | Failures | p50 | p95 | p99 | Requests/s | Redis hits | nginx hits |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| No cache | API directly, Redis response cache off | 7,849 | 0 | 370 ms | 550 ms | 650 ms | 131 | — | — |
| Redis | API directly, Redis response cache on | 22,176 | 0 | 120 ms | 230 ms | 300 ms | 369 | 100.0 % | — |
| Redis + nginx | Through nginx, 2 s micro-cache in front | 128,630 | 0 | 11 ms | 25 ms | 36 ms | 2,142 | 100.0 % | 100.0 % |

## Service time (one client)

With a single client no request waits behind another, so this is the time the stack itself needs per request. Under load, the numbers above add the time spent queueing.

| Scenario | p50 | p95 | p99 |
|---|---:|---:|---:|
| No cache | 5 ms | 11 ms | 16 ms |
| Redis | 3 ms | 6 ms | 10 ms |
| Redis + nginx | 1 ms | 2 ms | 4 ms |

## Per endpoint (p95)

| Endpoint | No cache | Redis | Redis + nginx |
|---|---:|---:|---:|
| `/v1/air/stations` | 580 ms | 230 ms | 25 ms |
| `/v1/air/stations/near` | 610 ms | 230 ms | 24 ms |
| `/v1/fx/rates` | 560 ms | 230 ms | 24 ms |
| `/v1/fx/{code}/history` | 540 ms | 230 ms | 24 ms |
| `/v1/quakes` | 540 ms | 230 ms | 25 ms |
| `/v1/quakes/near` | 570 ms | 230 ms | 25 ms |
| `/v1/quakes?min_mag` | 520 ms | 230 ms | 24 ms |

## Between rounds

The scenarios took turns within each round, so a slow moment on the machine hit all three. Mean ± standard deviation over the rounds:

| Scenario | Requests/s per round | Requests/s | p95 per round | p95 |
|---|---|---:|---|---:|
| No cache | 113, 131, 166 | 137 ± 27 | 640, 550, 420 ms | 537 ± 111 ms |
| Redis | 369, 361, 424 | 385 ± 34 | 230, 240, 180 ms | 217 ± 32 ms |
| Redis + nginx | 2,098, 2,463, 2,142 | 2,235 ± 199 | 26, 23, 25 ms | 25 ± 2 ms |

## How to read this

- *Redis hits* counts `X-Cache: HIT` and `STALE` responses; *nginx hits* counts `X-Micro-Cache: HIT`, `STALE` and `UPDATING`. A request answered by nginx never reaches the API, so its Redis status is the one nginx stored.
- Ingestion kept running during the test, so caches were invalidated whenever new earthquakes or readings arrived, as in production.
- Rate limits were lifted for the load generator; that is the only difference from the production configuration (see `docker-compose.loadtest.yml`).
- Machine: Docker on Linux 6.18.33.2-microsoft-standard-WSL2, 28 CPUs visible to the containers, 2 API processes (`API_WORKERS`). Absolute numbers depend on the machine; the ratios between scenarios are the point.

Reproduce with `loadtest/run.sh` (`USERS=100 DURATION=120s ROUNDS=5 loadtest/run.sh` for a longer run).
