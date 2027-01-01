"""The signed-in user's account and API keys.

Every query is scoped to the caller's user id. A key that belongs to someone else is
answered with 404, exactly like a key that does not exist, so ids cannot be probed
(OWASP API1, broken object level authorisation).
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from sqlalchemy import func, select

from app.api.auth import no_store
from app.auth.deps import CurrentUser, Sessions
from app.auth.tokens import new_api_key
from app.config import get_settings
from app.models import ApiKey, User
from app.problems import CONFLICT, NOT_FOUND
from app.schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyOut, MeOut, UserOut

router = APIRouter(prefix="/v1/me", tags=["accounts"], dependencies=[Depends(no_store)])

KeyId = Annotated[int, Path(ge=1, le=2**63 - 1)]

# Revoked keys listed next to the active ones (at most max_api_keys_per_user).
REVOKED_KEYS_SHOWN = 20


def _active_keys(user_id: int):
    return select(func.count()).where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))


@router.get("", response_model=MeOut)
def me(user: CurrentUser, sessions: Sessions):
    settings = get_settings()
    with sessions() as session:
        active = session.scalar(_active_keys(user.id))
    return MeOut(
        **UserOut.model_validate(user).model_dump(),
        active_api_keys=active,
        max_api_keys=settings.max_api_keys_per_user,
        limits={
            "anonymous_per_minute": settings.anonymous_per_minute,
            "api_key_per_minute": settings.api_key_per_minute,
            "api_key_per_day": settings.api_key_per_day,
        },
    )


@router.get("/keys", response_model=list[ApiKeyOut])
def list_keys(user: CurrentUser, sessions: Sessions):
    """Every active key, then the most recently revoked ones.

    Revoked keys are kept as a record, so creating and revoking keys in a loop would grow
    an unbounded list; the response shows at most REVOKED_KEYS_SHOWN of them.
    """
    mine = select(ApiKey).where(ApiKey.user_id == user.id)
    with sessions() as session:
        active = session.scalars(
            mine.where(ApiKey.revoked_at.is_(None)).order_by(ApiKey.created_at.desc())
        ).all()
        revoked = session.scalars(
            mine.where(ApiKey.revoked_at.is_not(None))
            .order_by(ApiKey.revoked_at.desc())
            .limit(REVOKED_KEYS_SHOWN)
        ).all()
        return [ApiKeyOut.model_validate(k) for k in [*active, *revoked]]


@router.post("/keys", status_code=201, response_model=ApiKeyCreated, responses=CONFLICT)
def create_key(body: ApiKeyCreate, user: CurrentUser, sessions: Sessions):
    """Create a key. The full key is in this response only; it is never shown again."""
    limit = get_settings().max_api_keys_per_user
    with sessions() as session:
        # Lock the user's row first: counting and inserting are two statements, and
        # without the lock parallel requests all saw room for one more key.
        session.execute(select(User.id).where(User.id == user.id).with_for_update())
        if session.scalar(_active_keys(user.id)) >= limit:
            raise HTTPException(
                status_code=409, detail=f"at most {limit} active keys; revoke one first"
            )
        generated = new_api_key()
        key = ApiKey(
            user_id=user.id,
            name=body.name,
            prefix=generated.prefix,
            secret_hash=generated.secret_hash,
        )
        session.add(key)
        session.commit()
        return ApiKeyCreated(**ApiKeyOut.model_validate(key).model_dump(), key=generated.plaintext)


@router.delete("/keys/{key_id}", status_code=204, responses=NOT_FOUND)
def revoke_key(key_id: KeyId, user: CurrentUser, sessions: Sessions):
    with sessions() as session:
        key = session.scalar(select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user.id))
        if key is None:
            raise HTTPException(status_code=404, detail="API key not found")
        if key.revoked_at is None:
            key.revoked_at = datetime.now(UTC)
            session.commit()
    return Response(status_code=204)
