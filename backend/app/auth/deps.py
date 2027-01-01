"""Who is calling, and may they? FastAPI dependencies for the API.

* Data endpoints accept anonymous calls (limited per IP) or an `X-API-Key` header (higher
  per-key limit plus a daily quota). A key that is present but invalid is rejected; it
  never silently falls back to anonymous access.
* Account endpoints need a dashboard session: `Authorization: Bearer tdgs_...`.

Keys are accepted only in a header, never in the query string, where they would end up in
access logs, browser history and Referer headers.
"""

import ipaddress
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Depends, Header, HTTPException, Request
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.ratelimit import Limit, RateLimiter, most_restrictive
from app.auth.tokens import digest_matches, is_session_token, sha256, split_api_key
from app.config import get_settings
from app.db import get_session_factory
from app.models import ApiKey, User, UserSession

Sessions = Annotated[sessionmaker[Session], Depends(get_session_factory)]

# last_used_at is written at most this often per key, not on every request.
LAST_USED_RESOLUTION_SECONDS = 60


@lru_cache
def get_limiter_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)


def get_rate_limiter() -> RateLimiter:
    return RateLimiter(get_limiter_redis())


Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]


@dataclass(frozen=True)
class Caller:
    kind: Literal["anonymous", "api_key"]
    bucket: str
    user_id: int | None = None
    key_id: int | None = None


def client_ip(request: Request) -> str:
    # nginx overwrites X-Forwarded-For with the real peer address and uvicorn reads it,
    # so this cannot be chosen by the client.
    return rate_limit_subject(request.client.host if request.client else "unknown")


def rate_limit_subject(address: str) -> str:
    """The unit an IP-based limit counts: one IPv4 address, or one IPv6 /64.

    An IPv6 client is usually given a whole /64, so counting single addresses would let
    it pick a new one for every request.
    """
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6 and ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    if ip.version == 6:
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def _unauthorized(detail: str, scheme: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": scheme})


def authenticate_api_key(sessions: sessionmaker[Session], value: str) -> ApiKey:
    parts = split_api_key(value)
    if parts is None:
        raise _unauthorized("invalid API key", "ApiKey")
    prefix, secret = parts
    with sessions() as session:
        key = session.scalar(select(ApiKey).where(ApiKey.prefix == prefix))
        user = session.get(User, key.user_id) if key else None
        if (
            key is None
            or key.revoked_at is not None
            or user is None
            or not user.is_active
            or not digest_matches(key.secret_hash, sha256(secret))
        ):
            raise _unauthorized("invalid API key", "ApiKey")
        session.expunge(key)
        return key


def _touch(sessions: sessionmaker[Session], key: ApiKey, redis: Redis) -> None:
    try:
        first = redis.set(f"key:touch:{key.id}", 1, nx=True, ex=LAST_USED_RESOLUTION_SECONDS)
    except RedisError:
        return
    if first:
        with sessions() as session:
            session.get(ApiKey, key.id).last_used_at = datetime.now(UTC)
            session.commit()


def caller(
    request: Request,
    sessions: Sessions,
    limiter: Limiter,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key", max_length=100)] = None,
) -> Caller:
    if x_api_key is None:
        return Caller("anonymous", f"ip:{client_ip(request)}")
    try:
        key = authenticate_api_key(sessions, x_api_key)
    except HTTPException:
        # Failed key checks are limited per IP, or guessing would be bounded only by
        # nginx. Allowed failures answer 401; past the limit, 429.
        limit = Limit("invalid_key", get_settings().invalid_key_per_minute, 60)
        _enforce(request, limiter, f"ip:{client_ip(request)}", [limit])
        raise
    _touch(sessions, key, limiter.redis)
    # The quota belongs to the account, not the key: otherwise more keys would mean more
    # quota, and revoking a key and creating a new one would reset it.
    return Caller("api_key", f"user:{key.user_id}", user_id=key.user_id, key_id=key.id)


def _enforce(request: Request, limiter: RateLimiter, bucket: str, limits: list[Limit]) -> None:
    decisions = [limiter.hit(bucket, limit) for limit in limits]
    decision = most_restrictive(decisions)
    request.state.rate_limit = decision
    if not decision.allowed:
        # A request refused by one limit must not use up the others either.
        for d in decisions:
            if d.allowed:
                limiter.release(bucket, d.limit)
        raise HTTPException(
            status_code=429,
            detail=f"rate limit exceeded ({decision.limit.name}); retry later",
            headers=decision.headers(),
        )


def enforce_rate_limit(
    request: Request, who: Annotated[Caller, Depends(caller)], limiter: Limiter
) -> Caller:
    settings = get_settings()
    if who.kind == "anonymous":
        limits = [Limit("anon_minute", settings.anonymous_per_minute, 60)]
    else:
        limits = [
            Limit("account_minute", settings.api_key_per_minute, 60),
            Limit("account_day", settings.api_key_per_day, 86_400),
        ]
    _enforce(request, limiter, who.bucket, limits)
    return who


def enforce_auth_rate_limit(request: Request, limiter: Limiter) -> None:
    """Stricter per-IP limit on login and registration (brute force, OWASP API2/API4)."""
    limit = Limit("auth_minute", get_settings().auth_per_minute, 60)
    _enforce(request, limiter, f"ip:{client_ip(request)}", [limit])


def enforce_account_rate_limit(request: Request, limiter: Limiter) -> None:
    """Per-IP limit on the account endpoints (/v1/me, logout), checked before the session.

    Not only nginx should stand between a client and the session lookups (OWASP API4).
    """
    limit = Limit("account_ip_minute", get_settings().account_per_minute, 60)
    _enforce(request, limiter, f"ip:{client_ip(request)}", [limit])


def current_user(
    sessions: Sessions,
    authorization: Annotated[str | None, Header(max_length=200)] = None,
) -> User:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not is_session_token(token):
        raise _unauthorized("not signed in", "Bearer")
    now = datetime.now(UTC)
    with sessions() as session:
        row = session.scalar(select(UserSession).where(UserSession.token_hash == sha256(token)))
        user = session.get(User, row.user_id) if row else None
        if (
            row is None
            or row.revoked_at is not None
            or row.expires_at <= now
            or user is None
            or not user.is_active
        ):
            raise _unauthorized("session expired or revoked", "Bearer")
        session.expunge(user)
        return user


def current_session_hash(
    authorization: Annotated[str | None, Header(max_length=200)] = None,
) -> str:
    _, _, token = (authorization or "").partition(" ")
    return sha256(token)


CurrentUser = Annotated[User, Depends(current_user)]
