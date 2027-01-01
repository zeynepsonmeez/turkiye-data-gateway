"""HTTP fetching for source adapters.

Upstream responses are untrusted (OWASP API10): the size is capped, redirects are not
followed, and every attempt has a timeout. Transient failures are retried with exponential
backoff and jitter; client errors are not.
"""

import random
import time
from collections.abc import Callable, Mapping

import httpx

USER_AGENT = "turkiye-data-gateway/0.1 (+https://github.com/zeynepsonmeez/turkiye-data-gateway)"
MAX_RESPONSE_BYTES = 5_000_000
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class FetchError(Exception):
    """The source could not be fetched."""


class NotFoundError(FetchError):
    """The source answered 404: the resource does not exist (e.g. no bulletin that day)."""


class _Retryable(Exception):
    pass


def new_client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(15.0, connect=5.0),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/xml, */*"},
        follow_redirects=False,
    )


def fetch_bytes(
    client: httpx.Client,
    url: str,
    params: Mapping[str, str] | None = None,
    *,
    attempts: int = 3,
    base_delay: float = 1.0,
    max_bytes: int = MAX_RESPONSE_BYTES,
    sleep: Callable[[float], None] = time.sleep,
) -> bytes:
    for attempt in range(1, attempts + 1):
        try:
            return _fetch_once(client, url, params, max_bytes)
        except (httpx.TransportError, _Retryable) as exc:
            if attempt == attempts:
                raise FetchError(f"{url}: gave up after {attempts} attempts ({exc})") from exc
            delay = base_delay * 2 ** (attempt - 1)
            # Jitter for retry spacing, not a secret: a non-cryptographic generator is right.
            sleep(delay + random.uniform(0, base_delay))  # noqa: S311  # nosec B311
    raise AssertionError("unreachable")


def _fetch_once(
    client: httpx.Client, url: str, params: Mapping[str, str] | None, max_bytes: int
) -> bytes:
    with client.stream("GET", url, params=params) as response:
        if response.status_code in RETRYABLE_STATUS:
            raise _Retryable(f"HTTP {response.status_code}")
        if response.status_code == 404:
            raise NotFoundError(f"{url}: HTTP 404")
        if response.status_code != 200:
            raise FetchError(f"{url}: unexpected HTTP {response.status_code}")

        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > max_bytes:
                raise FetchError(f"{url}: response larger than {max_bytes} bytes")
            chunks.append(chunk)
        return b"".join(chunks)
