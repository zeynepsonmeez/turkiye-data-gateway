"""A mixed, read-heavy workload modelled on what the web app requests.

Each simulated client sends requests back to back (no think time), so the numbers show
how much load the stack sustains, not how a single user experiences it. The share of
cache hits is recorded from the X-Cache and X-Micro-Cache headers.
"""

import json
import os
import random
from collections import Counter

from locust import FastHttpUser, constant, events, task

POINTS = [
    (41.01, 28.98),  # Istanbul
    (39.93, 32.86),  # Ankara
    (38.42, 27.14),  # Izmir
    (37.00, 35.32),  # Adana
    (40.19, 29.06),  # Bursa
    (36.89, 30.71),  # Antalya
]
CURRENCIES = ["usd", "eur", "gbp", "chf", "jpy"]

api_cache: Counter[str] = Counter()
micro_cache: Counter[str] = Counter()


class ApiClient(FastHttpUser):
    wait_time = constant(0)

    def _get(self, path: str, name: str) -> None:
        with self.client.get(path, name=name, catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
                return
            api_cache[response.headers.get("X-Cache", "none")] += 1
            micro_cache[response.headers.get("X-Micro-Cache", "none")] += 1

    @task(4)
    def quakes_latest(self) -> None:
        self._get("/v1/quakes", "/v1/quakes")

    @task(3)
    def quakes_by_magnitude(self) -> None:
        self._get(f"/v1/quakes?min_mag={random.choice([2, 3, 4])}", "/v1/quakes?min_mag")

    @task(2)
    def quakes_near(self) -> None:
        lat, lon = random.choice(POINTS)
        self._get(f"/v1/quakes/near?lat={lat}&lon={lon}&radius_km=200", "/v1/quakes/near")

    @task(3)
    def fx_rates(self) -> None:
        self._get("/v1/fx/rates", "/v1/fx/rates")

    @task(2)
    def fx_history(self) -> None:
        self._get(f"/v1/fx/{random.choice(CURRENCIES)}/history", "/v1/fx/{code}/history")

    @task(2)
    def air_stations(self) -> None:
        self._get("/v1/air/stations", "/v1/air/stations")

    @task(1)
    def air_near(self) -> None:
        lat, lon = random.choice(POINTS[:1])
        self._get(f"/v1/air/stations/near?lat={lat}&lon={lon}", "/v1/air/stations/near")


@events.quitting.add_listener
def save_cache_counts(environment, **_kwargs) -> None:
    mode = os.environ.get("LOADTEST_MODE", "unnamed")
    with open(f"/results/{mode}_cache.json", "w") as handle:
        json.dump({"api": dict(api_cache), "micro": dict(micro_cache)}, handle)
