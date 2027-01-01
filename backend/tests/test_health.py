from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_live_returns_ok() -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_reports_unavailable_without_dependencies(monkeypatch) -> None:
    import app.main as main

    class Broken:
        def connect(self):
            raise ConnectionError

        def ping(self):
            raise ConnectionError

    monkeypatch.setattr(main, "get_engine", lambda: Broken())
    monkeypatch.setattr(main, "get_redis", lambda: Broken())
    monkeypatch.setattr(main, "get_cache_redis", lambda: Broken())

    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "checks": {"database": "unavailable", "redis": "unavailable", "cache": "unavailable"}
    }


def test_ready_without_the_response_cache(monkeypatch) -> None:
    # The cache fails open, so the API is still ready without it.
    import app.main as main

    class Up:
        def connect(self):
            class Connection:
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

                def execute(self, _):
                    return None

            return Connection()

        def ping(self):
            return True

    class Down:
        def ping(self):
            raise ConnectionError

    monkeypatch.setattr(main, "get_engine", lambda: Up())
    monkeypatch.setattr(main, "get_redis", lambda: Up())
    monkeypatch.setattr(main, "get_cache_redis", lambda: Down())

    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["checks"]["cache"] == "unavailable"
