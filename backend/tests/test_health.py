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

    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"checks": {"database": "unavailable", "redis": "unavailable"}}
