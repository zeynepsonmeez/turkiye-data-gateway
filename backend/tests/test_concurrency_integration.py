"""Limits that must hold under concurrent requests.

Found in an external review: the lockout counter and the key cap were read, changed in
Python and written back, so parallel requests overwrote each other's updates.
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.caching.http import get_response_cache
from app.caching.store import ResponseCache
from app.config import get_settings
from app.db import get_session_factory
from app.main import app
from app.models import ApiKey, User

pytestmark = pytest.mark.integration

PASSWORD = "correct horse battery staple"
PARALLEL = 30


@pytest.fixture
def client(session_factory, monkeypatch):
    # Lift the per-IP login limit so that only the account lockout is under test.
    monkeypatch.setattr(get_settings(), "auth_per_minute", 10_000)
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_response_cache] = lambda: ResponseCache(fakeredis.FakeRedis())
    yield TestClient(app)
    app.dependency_overrides.clear()


def in_parallel(count: int, call) -> list:
    start = Barrier(count)

    def run(_):
        start.wait()
        return call()

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(run, range(count)))


def test_parallel_wrong_passwords_lock_the_account(client, session_factory) -> None:
    client.post("/v1/auth/register", json={"email": "ada@example.com", "password": PASSWORD})
    wrong = {"email": "ada@example.com", "password": "wrong horse battery staple"}

    statuses = in_parallel(PARALLEL, lambda: client.post("/v1/auth/login", json=wrong).status_code)

    assert set(statuses) == {401}
    with session_factory() as session:
        user = session.scalar(select(User))
        assert user.locked_until is not None, f"not locked after {PARALLEL} parallel failures"
    # Locked: even the right password is refused.
    right = {"email": "ada@example.com", "password": PASSWORD}
    assert client.post("/v1/auth/login", json=right).status_code == 401


def test_parallel_key_creation_respects_the_cap(client, session_factory) -> None:
    body = {"email": "ada@example.com", "password": PASSWORD}
    client.post("/v1/auth/register", json=body)
    token = client.post("/v1/auth/login", json=body).json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    cap = get_settings().max_api_keys_per_user

    statuses = in_parallel(
        PARALLEL,
        lambda: client.post("/v1/me/keys", json={"name": "k"}, headers=auth).status_code,
    )

    assert statuses.count(201) == cap
    assert statuses.count(409) == PARALLEL - cap
    with session_factory() as session:
        active = session.scalar(
            select(func.count()).select_from(ApiKey).where(ApiKey.revoked_at.is_(None))
        )
        assert active == cap
