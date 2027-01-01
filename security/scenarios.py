"""Attack scenarios against a local stack, with their evidence.

Run by security/scenarios.sh in a container on the stack's network, with the rate limits
lifted. Each scenario prints what it did, what it measured and whether the expectation
held. Standard library only.

    python scenarios.py http://nginx:8080 quota|fragmentation|timing|pressure-load
"""

import json
import math
import random
import secrets
import statistics
import sys
import time
import urllib.error
import urllib.request

BASE = sys.argv[1]


def call(method: str, path: str, body=None, headers=None):
    headers = {"Content-Type": "application/json", **(headers or {})}
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 (fixed base)
            raw = response.read()
            # The headers object itself: look-ups ignore case (uvicorn sends them lowercase).
            return response.status, response.headers, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read()
        return error.code, error.headers, json.loads(raw) if raw else None


def account() -> tuple[str, str, dict]:
    email = f"scenario-{secrets.token_hex(4)}@example.com"
    password = secrets.token_urlsafe(24)
    assert call("POST", "/v1/auth/register", {"email": email, "password": password})[0] == 201
    _, _, session = call("POST", "/v1/auth/login", {"email": email, "password": password})
    return email, password, {"Authorization": f"Bearer {session['access_token']}"}


def result(ok: bool, text: str) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {text}")


def quota() -> None:
    """Revoking a key and creating a new one must not reset the account's quota."""
    _, _, auth = account()
    remaining = []
    for round_ in range(3):
        _, _, key = call("POST", "/v1/me/keys", {"name": f"round-{round_}"}, auth)
        for _ in range(5):
            _, headers, _ = call("GET", "/v1/meta/sources", headers={"X-API-Key": key["key"]})
        remaining.append(int(headers["RateLimit-Remaining"]))
        assert call("DELETE", f"/v1/me/keys/{key['id']}", headers=auth)[0] == 204
    # The scan overlay lifts the limits to 100,000,000 so that scanners are not throttled;
    # what is tested is that the count keeps falling, not its size.
    limit = int(headers["RateLimit-Limit"])
    print(f"RateLimit-Remaining after 5 requests with each new key: {remaining} (limit {limit:,},")
    print("raised for the scan; in production it is 600 a minute, 10,000 a day per account)")
    result(remaining[0] > remaining[1] > remaining[2], "the count carries over from key to key")


def fragmentation() -> None:
    """Junk query parameters bypass nginx's 2 s micro-cache but not the Redis cache."""
    path = "/v1/quakes?min_mag=3&limit=5"
    call("GET", path)  # fill
    micro, redis = [], []
    for i in range(20):
        _, headers, _ = call("GET", f"{path}&x={i}")
        micro.append(headers.get("X-Micro-Cache"))
        redis.append(headers.get("X-Cache"))
    print("nginx micro-cache:", sorted(set(micro)), " Redis cache:", sorted(set(redis)))
    result(set(redis) == {"HIT"}, "20 junk variants all hit one normalised Redis entry")


def rank_sum_z(a: list[float], b: list[float]) -> float:
    """Mann-Whitney U as a z score (normal approximation, no ties expected)."""
    ranked = sorted([(v, 0) for v in a] + [(v, 1) for v in b])
    rank_a = sum(rank for rank, (_, group) in enumerate(ranked, 1) if group == 0)
    n1, n2 = len(a), len(b)
    u = rank_a - n1 * (n1 + 1) / 2
    mean, sd = n1 * n2 / 2, math.sqrt(n1 * n2 * (n1 + n2 + 1) / 12)
    return (u - mean) / sd


def timing(samples: int = 400) -> None:
    """Wrong password for an existing account vs an unknown e-mail: same time?

    The scan overlay lifts the lockout, so every attempt on the existing account takes the
    full path (password check and failure counter); a locked account would hide it.
    """
    email, _, _ = account()
    existing, unknown = [], []
    order = ["existing", "unknown"] * samples
    random.shuffle(order)  # interleaved, so drift over time affects both equally
    for kind in order:
        target = email if kind == "existing" else f"nobody-{secrets.token_hex(4)}@example.com"
        start = time.perf_counter()
        status, _, _ = call("POST", "/v1/auth/login", {"email": target, "password": "wrong " * 3})
        elapsed = (time.perf_counter() - start) * 1000
        assert status == 401, status
        (existing if kind == "existing" else unknown).append(elapsed)
    z = rank_sum_z(existing, unknown)
    p = math.erfc(abs(z) / math.sqrt(2))  # two-sided, normal approximation
    print(
        f"{samples} logins each. median existing {statistics.median(existing):.1f} ms, "
        f"unknown {statistics.median(unknown):.1f} ms; Mann-Whitney z = {z:.2f}, "
        f"two-sided p = {p:.2f}"
    )
    result(
        abs(z) < 3,
        "no distinguishable difference (the threshold is |z| >= 3, i.e. two-sided p <= 0.003)",
    )


def pressure_load(requests: int = 3000) -> None:
    """Fill the response cache with distinct entries; the API must keep answering."""
    failures = 0
    for i in range(requests):
        lat = 36 + (i % 60) * 0.1
        lon = 26 + (i // 60) * 0.1
        status, _, _ = call("GET", f"/v1/quakes/near?lat={lat:.1f}&lon={lon:.1f}&radius_km=50")
        failures += status != 200
    print(f"{requests} distinct requests, {failures} not answered with 200")
    result(failures == 0, "the API kept answering while the cache was full")


if __name__ == "__main__":
    {"quota": quota, "fragmentation": fragmentation, "timing": timing, "pressure-load": pressure_load}[
        sys.argv[2]
    ]()
