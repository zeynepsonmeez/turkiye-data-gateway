"""Errors follow RFC 9457 and never echo submitted values."""

import fakeredis
import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.caching.http import get_response_cache
from app.caching.store import ResponseCache
from app.db import get_session_factory
from app.main import app

SECRET = "MySecretPassphrase-" + "x" * 1020


@pytest.fixture
def client():
    app.dependency_overrides[get_session_factory] = lambda: None
    app.dependency_overrides[get_response_cache] = lambda: ResponseCache(fakeredis.FakeRedis())
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.clear()


def test_errors_are_problem_details(client: TestClient) -> None:
    response = client.get("/v1/me")

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Unauthorized",
        "status": 401,
        "detail": "not signed in",
        "instance": "/v1/me",
    }
    # Headers set on the error survive the conversion.
    assert response.headers["www-authenticate"] == "Bearer"


def test_validation_errors_list_fields_without_echoing_values(client: TestClient) -> None:
    response = client.post(
        "/v1/auth/register", json={"email": "ada@example.com", "password": SECRET}
    )

    body = response.json()
    assert response.status_code == 422
    assert body["title"] == "Unprocessable Content"
    assert body["errors"][0]["loc"] == ["body", "password"]
    assert "MySecretPassphrase" not in response.text
    assert "input" not in body["errors"][0]


def test_unknown_paths_are_problem_details(client: TestClient) -> None:
    response = client.get("/v1/nothing-here")

    assert response.status_code == 404
    assert response.json()["instance"] == "/v1/nothing-here"


def test_unexpected_errors_are_generic(client: TestClient) -> None:
    router = APIRouter()

    @router.get("/boom-for-test")
    def boom() -> None:
        raise RuntimeError("database password is hunter2")

    app.include_router(router)
    try:
        response = client.get("/boom-for-test")
    finally:
        app.router.routes = [
            r for r in app.router.routes if getattr(r, "path", "") != "/boom-for-test"
        ]

    assert response.status_code == 500
    assert response.json()["detail"] == "an unexpected error occurred"
    assert "hunter2" not in response.text


def test_openapi_documents_error_responses(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]

    quake = paths["/v1/quakes/{quake_id}"]["get"]["responses"]
    assert {"200", "401", "404", "422", "429"} <= set(quake)
    assert "application/problem+json" in quake["404"]["content"]
    assert "Retry-After" in quake["429"]["headers"]
    assert {"201", "409"} <= set(paths["/v1/me/keys"]["post"]["responses"])
    assert "401" in paths["/v1/auth/login"]["post"]["responses"]
