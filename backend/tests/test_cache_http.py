import pytest
from starlette.requests import Request

from app.caching.http import _etag_matches, to_response
from app.caching.store import CachedBody, CachePolicy

POLICY = CachePolicy(namespace="quakes", fresh_seconds=30, stale_seconds=300)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, False),
        ('"abc"', True),
        ('W/"abc"', True),
        ('"x", "abc"', True),
        ("*", True),
        ('"abd"', False),
        ("abc", False),
    ],
)
def test_etag_matching(header, expected) -> None:
    assert _etag_matches(header, "abc") is expected


def request_with(headers: dict[str, str]) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "method": "GET", "headers": raw})


def test_response_carries_cache_headers() -> None:
    cached = CachedBody(b"{}", "abc", "hit", 12)

    response = to_response(request_with({}), cached, POLICY)

    assert response.status_code == 200
    assert response.headers["etag"] == '"abc"'
    assert response.headers["cache-control"] == "public, max-age=12, stale-while-revalidate=300"
    assert response.headers["x-cache"] == "HIT"


def test_matching_etag_gives_304_without_a_body() -> None:
    cached = CachedBody(b'{"big": "payload"}', "abc", "hit", 12)

    response = to_response(request_with({"If-None-Match": '"abc"'}), cached, POLICY)

    assert response.status_code == 304
    assert response.body == b""
    assert response.headers["etag"] == '"abc"'
