"""Accounts, sessions, API keys and rate limits through the HTTP API.

These cover OWASP API1 (object level authorisation), API2 (authentication) and API4
(resource consumption).
"""

from datetime import UTC, datetime, timedelta

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.api.me import REVOKED_KEYS_SHOWN
from app.auth.tokens import sha256
from app.caching.http import get_response_cache
from app.caching.store import ResponseCache
from app.config import get_settings
from app.db import get_session_factory
from app.main import app
from app.models import ApiKey, User, UserSession

pytestmark = pytest.mark.integration

PASSWORD = "correct horse battery staple"


@pytest.fixture
def client(session_factory):
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_response_cache] = lambda: ResponseCache(fakeredis.FakeRedis())
    yield TestClient(app)
    app.dependency_overrides.clear()


def register(client: TestClient, email: str = "ada@example.com", password: str = PASSWORD):
    return client.post("/v1/auth/register", json={"email": email, "password": password})


def login(client: TestClient, email: str = "ada@example.com", password: str = PASSWORD):
    return client.post("/v1/auth/login", json={"email": email, "password": password})


def signed_in(client: TestClient, email: str = "ada@example.com") -> dict[str, str]:
    register(client, email)
    token = login(client, email).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def create_key(client: TestClient, auth: dict[str, str], name: str = "laptop") -> dict:
    response = client.post("/v1/me/keys", json={"name": name}, headers=auth)
    assert response.status_code == 201
    return response.json()


# -- registration and login (API2) ----------------------------------------------------------


def test_register_normalises_email_and_hashes_the_password(client, session_factory) -> None:
    response = register(client, "Ada@Example.COM")

    assert response.status_code == 201
    assert response.json()["email"] == "ada@example.com"
    assert "password" not in response.text
    assert response.headers["cache-control"] == "no-store"
    with session_factory() as session:
        stored = session.scalar(select(User.password_hash))
        assert stored.startswith("$argon2id$") and PASSWORD not in stored


def test_register_rejects_weak_passwords_and_duplicates(client) -> None:
    assert register(client, password="short").status_code == 422
    assert register(client, password="password1234").status_code == 422
    assert register(client).status_code == 201
    assert register(client, "ADA@example.com").status_code == 409


def test_register_rejects_unknown_fields(client) -> None:
    body = {"email": "ada@example.com", "password": PASSWORD, "is_active": False}
    assert client.post("/v1/auth/register", json=body).status_code == 422


def test_login_returns_a_session_token(client) -> None:
    register(client)
    body = login(client).json()

    assert body["access_token"].startswith("tdgs_")
    assert body["token_type"] == "bearer"
    me = client.get("/v1/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200


def test_unknown_email_and_wrong_password_look_the_same(client) -> None:
    register(client)

    unknown = login(client, "nobody@example.com")
    wrong = login(client, password="wrong horse battery staple")

    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()


def test_account_locks_after_repeated_failures(client, session_factory, monkeypatch) -> None:
    # In production the per-IP login limit slows this down; lockout is what stops an
    # attacker spread over many addresses. Lift the IP limit to test the lockout alone.
    monkeypatch.setattr(get_settings(), "auth_per_minute", 1_000)
    register(client)
    for _ in range(get_settings().lockout_after_failures):
        login(client, password="wrong horse battery staple")

    # Even the right password is refused while locked, with the same message.
    locked = login(client)
    assert locked.status_code == 401
    assert locked.json()["detail"] == "incorrect e-mail or password"

    with session_factory() as session:
        session.execute(update(User).values(locked_until=datetime.now(UTC) - timedelta(seconds=1)))
        session.commit()
    assert login(client).status_code == 200


def test_login_is_rate_limited_per_ip(client) -> None:
    for _ in range(get_settings().auth_per_minute):
        login(client, "nobody@example.com")

    response = login(client, "nobody@example.com")
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0


# -- sessions -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "header",
    [None, "Bearer", "Bearer not-a-token", "Basic dXNlcjpwYXNz", "Bearer tdgs_" + "x" * 43],
)
def test_account_endpoints_need_a_valid_session(client, header) -> None:
    headers = {"Authorization": header} if header else {}
    response = client.get("/v1/me", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_logout_revokes_the_token(client) -> None:
    auth = signed_in(client)

    assert client.post("/v1/auth/logout", headers=auth).status_code == 204
    assert client.get("/v1/me", headers=auth).status_code == 401


def test_expired_sessions_are_refused(client, session_factory) -> None:
    auth = signed_in(client)
    with session_factory() as session:
        session.execute(update(UserSession).values(expires_at=datetime.now(UTC)))
        session.commit()

    assert client.get("/v1/me", headers=auth).status_code == 401


# -- API keys (API1, API2) ------------------------------------------------------------------


def test_key_is_shown_once_and_stored_as_a_hash(client, session_factory) -> None:
    auth = signed_in(client)
    created = create_key(client, auth)

    assert created["key"].startswith(f"tdg_{created['prefix']}_")
    listed = client.get("/v1/me/keys", headers=auth).json()
    assert [k["id"] for k in listed] == [created["id"]]
    assert "key" not in listed[0]
    # The secret may itself contain "_", so split only on the two separators.
    _, prefix, secret = created["key"].split("_", 2)
    assert prefix == created["prefix"]
    with session_factory() as session:
        stored = session.scalar(select(ApiKey.secret_hash))
        assert stored == sha256(secret)
        assert secret not in stored


def test_a_user_cannot_see_or_revoke_another_users_key(client) -> None:
    ada = signed_in(client, "ada@example.com")
    bob = signed_in(client, "bob@example.com")
    adas_key = create_key(client, ada)

    assert client.get("/v1/me/keys", headers=bob).json() == []
    # 404, not 403: the response does not even confirm that the key exists.
    assert client.delete(f"/v1/me/keys/{adas_key['id']}", headers=bob).status_code == 404
    assert client.delete("/v1/me/keys/999999", headers=bob).status_code == 404
    assert client.get("/v1/quakes", headers={"X-API-Key": adas_key["key"]}).status_code == 200


def test_key_count_is_capped(client) -> None:
    auth = signed_in(client)
    for i in range(get_settings().max_api_keys_per_user):
        create_key(client, auth, f"key {i}")

    assert client.post("/v1/me/keys", json={"name": "one more"}, headers=auth).status_code == 409


@pytest.mark.parametrize("name", ["", "x" * 65, "<script>", "a\nb"])
def test_key_names_are_validated(client, name) -> None:
    auth = signed_in(client)
    assert client.post("/v1/me/keys", json={"name": name}, headers=auth).status_code == 422


def test_the_key_list_stays_bounded(client) -> None:
    # Found in a second review: revoked keys piled up in an unpaginated list.
    auth = signed_in(client)
    for i in range(REVOKED_KEYS_SHOWN + 5):
        key = create_key(client, auth, f"old-{i}")
        assert client.delete(f"/v1/me/keys/{key['id']}", headers=auth).status_code == 204
    active = [create_key(client, auth, f"now-{i}")["id"] for i in range(3)]

    listed = client.get("/v1/me/keys", headers=auth).json()

    assert len(listed) == 3 + REVOKED_KEYS_SHOWN
    assert [k["id"] for k in listed[:3]] == active[::-1]  # active first, newest first
    revoked = listed[3:]
    assert all(k["revoked_at"] for k in revoked)
    assert revoked[0]["name"] == f"old-{REVOKED_KEYS_SHOWN + 4}"  # most recently revoked


def test_revoked_keys_stop_working(client) -> None:
    auth = signed_in(client)
    key = create_key(client, auth)

    assert client.delete(f"/v1/me/keys/{key['id']}", headers=auth).status_code == 204
    response = client.get("/v1/quakes", headers={"X-API-Key": key["key"]})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "ApiKey"


@pytest.mark.parametrize(
    "value", ["nonsense", "tdg_00000000_" + "a" * 43, "tdgs_" + "a" * 43, "tdg_' OR 1=1 --"]
)
def test_invalid_keys_are_rejected_not_treated_as_anonymous(client, value) -> None:
    assert client.get("/v1/quakes", headers={"X-API-Key": value}).status_code == 401


def test_a_tampered_secret_is_rejected(client) -> None:
    auth = signed_in(client)
    key = create_key(client, auth)["key"]
    tampered = key[:-1] + ("A" if key[-1] != "A" else "B")

    assert client.get("/v1/quakes", headers={"X-API-Key": tampered}).status_code == 401


def test_keys_record_when_they_were_last_used(client) -> None:
    auth = signed_in(client)
    key = create_key(client, auth)
    client.get("/v1/quakes", headers={"X-API-Key": key["key"]})

    assert client.get("/v1/me/keys", headers=auth).json()[0]["last_used_at"] is not None


# -- rate limits and quotas (API4) ----------------------------------------------------------


def test_anonymous_calls_are_limited_per_ip(client) -> None:
    limit = get_settings().anonymous_per_minute
    first = client.get("/v1/meta/sources")
    assert first.headers["ratelimit-limit"] == str(limit)
    assert first.headers["ratelimit-remaining"] == str(limit - 1)

    for _ in range(limit - 1):
        client.get("/v1/meta/sources")
    refused = client.get("/v1/meta/sources")

    assert refused.status_code == 429
    assert "retry-after" in refused.headers


def test_an_api_key_gets_its_own_higher_limit(client) -> None:
    auth = signed_in(client)
    key = create_key(client, auth)["key"]
    for _ in range(get_settings().anonymous_per_minute):
        client.get("/v1/meta/sources")
    assert client.get("/v1/meta/sources").status_code == 429

    keyed = client.get("/v1/meta/sources", headers={"X-API-Key": key})
    assert keyed.status_code == 200
    assert int(keyed.headers["ratelimit-limit"]) == get_settings().api_key_per_minute


def use_up_daily_quota(client, rate_limiter, auth) -> None:
    user_id = client.get("/v1/me", headers=auth).json()["id"]
    window = int(rate_limiter.clock() // 86_400)
    rate_limiter.redis.set(
        f"rl:account_day:user:{user_id}:{window}", get_settings().api_key_per_day
    )


def test_daily_quota_applies_to_the_account(client, rate_limiter) -> None:
    auth = signed_in(client)
    first = create_key(client, auth, "first")
    second = create_key(client, auth, "second")
    use_up_daily_quota(client, rate_limiter, auth)

    # Every key of the account shares the quota.
    for key in (first, second):
        response = client.get("/v1/meta/sources", headers={"X-API-Key": key["key"]})
        assert response.status_code == 429
        assert "account_day" in response.json()["detail"]


def test_a_new_key_does_not_reset_the_quota(client, rate_limiter) -> None:
    # Found in a second review: revoking a key and creating a new one reset the quota.
    auth = signed_in(client)
    old = create_key(client, auth)
    use_up_daily_quota(client, rate_limiter, auth)
    assert client.delete(f"/v1/me/keys/{old['id']}", headers=auth).status_code == 204

    new = create_key(client, auth)
    assert client.get("/v1/meta/sources", headers={"X-API-Key": new["key"]}).status_code == 429


def test_accounts_have_separate_quotas(client, rate_limiter) -> None:
    mine = signed_in(client, "ada@example.com")
    theirs = signed_in(client, "grace@example.com")
    use_up_daily_quota(client, rate_limiter, mine)

    key = create_key(client, theirs)["key"]
    assert client.get("/v1/meta/sources", headers={"X-API-Key": key}).status_code == 200


def test_account_endpoints_are_rate_limited_per_ip(client) -> None:
    # Found in a second review: /v1/me and logout were limited only by nginx.
    auth = signed_in(client)
    for _ in range(get_settings().account_per_minute):
        assert client.get("/v1/me", headers=auth).status_code == 200
    assert client.get("/v1/me/keys", headers=auth).status_code == 429
    refused = client.post("/v1/auth/logout", headers=auth)
    assert refused.status_code == 429
    assert "retry-after" in refused.headers


def test_signed_out_requests_count_towards_the_account_limit(client) -> None:
    for _ in range(get_settings().account_per_minute):
        assert client.get("/v1/me").status_code == 401
    assert client.get("/v1/me").status_code == 429


def test_health_endpoints_are_not_rate_limited(client) -> None:
    for _ in range(get_settings().anonymous_per_minute + 5):
        assert client.get("/health/live").status_code == 200


def test_invalid_api_keys_are_rate_limited_per_ip(client) -> None:
    # Found in an external review: invalid keys were rejected before the limiter ran,
    # so guessing was limited only by nginx.
    headers = {"X-API-Key": "tdg_00000000_" + "a" * 43}
    statuses = [client.get("/v1/meta/sources", headers=headers).status_code for _ in range(40)]

    assert statuses[0] == 401
    assert 429 in statuses
