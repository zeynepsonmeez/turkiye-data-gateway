"""Security tests that fill the gaps between the feature tests and the OWASP API Security
Top 10 (2023). docs/SECURITY.md maps every category to the tests that cover it.
"""

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.caching.http import get_response_cache
from app.caching.store import ResponseCache
from app.db import get_session_factory
from app.main import app

pytestmark = pytest.mark.integration

PASSWORD = "correct horse battery staple"
INTERNAL_FIELDS = ("password_hash", "secret_hash", "token_hash", "failed_logins", "locked_until")

SQL_PAYLOADS = [
    "' OR '1'='1",
    "1; DROP TABLE quakes; --",
    "1 UNION SELECT password_hash FROM users --",
    "') OR pg_sleep(5) --",
]


@pytest.fixture
def client(session_factory):
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_response_cache] = lambda: ResponseCache(fakeredis.FakeRedis())
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def account(client: TestClient) -> dict[str, str]:
    body = {"email": "ada@example.com", "password": PASSWORD}
    client.post("/v1/auth/register", json=body)
    token = client.post("/v1/auth/login", json=body).json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    key = client.post("/v1/me/keys", json={"name": "laptop"}, headers=auth).json()["key"]
    return {"session": token, "key": key}


# -- API3: broken object property level authorisation -----------------------------------


def test_responses_never_expose_internal_fields(client: TestClient, account) -> None:
    auth = {"Authorization": f"Bearer {account['session']}"}
    bodies = [
        client.get("/v1/me", headers=auth).text,
        client.get("/v1/me/keys", headers=auth).text,
        client.post("/v1/me/keys", json={"name": "ci"}, headers=auth).text,
        client.post(
            "/v1/auth/register", json={"email": "bob@example.com", "password": PASSWORD}
        ).text,
    ]
    for body in bodies:
        for field in INTERNAL_FIELDS:
            assert field not in body


@pytest.mark.parametrize(
    "extra", [{"is_active": False}, {"id": 1}, {"failed_logins": 0}, {"user_id": 1}]
)
def test_clients_cannot_set_server_controlled_fields(client: TestClient, account, extra) -> None:
    auth = {"Authorization": f"Bearer {account['session']}"}
    body = {"email": "eve@example.com", "password": PASSWORD, **extra}

    assert client.post("/v1/auth/register", json=body).status_code == 422
    assert client.post("/v1/me/keys", json={"name": "x", **extra}, headers=auth).status_code == 422


# -- API5: broken function level authorisation -----------------------------------------


def test_an_api_key_cannot_manage_the_account(client: TestClient, account) -> None:
    key = {"X-API-Key": account["key"]}

    assert client.get("/v1/me", headers=key).status_code == 401
    assert client.get("/v1/me/keys", headers=key).status_code == 401
    assert client.post("/v1/me/keys", json={"name": "x"}, headers=key).status_code == 401
    # A key is not a bearer token either.
    bearer = {"Authorization": f"Bearer {account['key']}"}
    assert client.get("/v1/me", headers=bearer).status_code == 401


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize(
    "path", ["/v1/quakes", "/v1/quakes/1", "/v1/fx/rates", "/v1/air/stations", "/v1/meta/sources"]
)
def test_data_endpoints_are_read_only(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 405


# -- SQL injection (API8 / OWASP A03) ----------------------------------------------------


@pytest.mark.parametrize("payload", SQL_PAYLOADS)
@pytest.mark.parametrize(
    "template",
    [
        "/v1/quakes?min_mag={}",
        "/v1/quakes?bbox={}",
        "/v1/quakes?source={}",
        "/v1/quakes?since={}",
        "/v1/quakes/{}",
        "/v1/fx/rates?codes={}",
        "/v1/fx/{}/history",
        "/v1/air/stations/{}/readings",
    ],
)
def test_sql_in_parameters_is_rejected_as_invalid_input(
    client: TestClient, template: str, payload: str
) -> None:
    response = client.get(template.format(payload))
    # Validation refuses the value before it reaches a query; nothing is executed.
    assert response.status_code in (404, 422)
    assert "syntax error" not in response.text.lower()


@pytest.mark.parametrize("payload", SQL_PAYLOADS)
def test_sql_in_credentials_is_treated_as_data(client: TestClient, payload: str) -> None:
    response = client.post("/v1/auth/login", json={"email": "ada@example.com", "password": payload})
    assert response.status_code == 401
    email = client.post("/v1/auth/login", json={"email": payload, "password": PASSWORD})
    assert email.status_code == 422


def test_key_names_outside_the_allowlist_are_rejected(client: TestClient, account) -> None:
    auth = {"Authorization": f"Bearer {account['session']}"}

    for name in ("x' OR 1=1 --", 'a"; DROP TABLE users; --', "<script>"):
        assert client.post("/v1/me/keys", json={"name": name}, headers=auth).status_code == 422


def test_sql_keywords_in_an_allowed_key_name_are_stored_as_data(
    client: TestClient, account
) -> None:
    auth = {"Authorization": f"Bearer {account['session']}"}
    name = "1 OR 1 -- DROP TABLE users"

    created = client.post("/v1/me/keys", json={"name": name}, headers=auth)

    assert created.status_code == 201
    assert created.json()["name"] == name
    names = [k["name"] for k in client.get("/v1/me/keys", headers=auth).json()]
    assert sorted(names) == sorted(["laptop", name])


# -- API8: security misconfiguration ----------------------------------------------------


def test_errors_do_not_leak_internals(client: TestClient) -> None:
    for response in (
        client.get("/v1/quakes/999999999"),
        client.get("/v1/quakes?bbox=x"),
        client.get("/v1/nope"),
    ):
        text = response.text.lower()
        assert "traceback" not in text
        assert "sqlalchemy" not in text
        assert "psycopg" not in text


def test_cors_is_not_enabled(client: TestClient) -> None:
    response = client.options(
        "/v1/quakes",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in response.headers
