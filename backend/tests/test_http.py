import httpx
import pytest

from app.ingest.http import FetchError, fetch_bytes

URL = "https://example.test/data"


def client_returning(*responses: httpx.Response | Exception) -> tuple[httpx.Client, list]:
    calls: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def test_retries_transient_failures_with_backoff() -> None:
    client, calls = client_returning(
        httpx.Response(503), httpx.ConnectError("boom"), httpx.Response(200, content=b"ok")
    )
    delays: list[float] = []

    assert fetch_bytes(client, URL, sleep=delays.append, base_delay=1.0) == b"ok"
    assert len(calls) == 3
    assert 1.0 <= delays[0] < 2.0
    assert 2.0 <= delays[1] < 3.0


def test_gives_up_after_the_last_attempt() -> None:
    client, calls = client_returning(*[httpx.Response(502)] * 3)

    with pytest.raises(FetchError, match="gave up after 3 attempts"):
        fetch_bytes(client, URL, sleep=lambda _: None)
    assert len(calls) == 3


@pytest.mark.parametrize("status", [301, 400, 403, 404])
def test_does_not_retry_or_follow_non_200(status: int) -> None:
    client, calls = client_returning(
        httpx.Response(status, headers={"Location": "http://169.254.169.254/"})
    )

    with pytest.raises(FetchError, match=f"HTTP {status}"):
        fetch_bytes(client, URL, sleep=lambda _: None)
    assert len(calls) == 1


def test_rejects_oversized_responses() -> None:
    client, _ = client_returning(httpx.Response(200, content=b"x" * 2_000))

    with pytest.raises(FetchError, match="larger than 1000 bytes"):
        fetch_bytes(client, URL, max_bytes=1_000, sleep=lambda _: None)
