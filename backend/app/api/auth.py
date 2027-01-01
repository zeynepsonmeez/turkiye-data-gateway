from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from starlette.background import BackgroundTask

from app.auth.deps import (
    CurrentUser,
    Sessions,
    current_session_hash,
    enforce_account_rate_limit,
    enforce_auth_rate_limit,
)
from app.auth.passwords import (
    WeakPasswordError,
    check_policy,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.auth.tokens import new_session_token, sha256
from app.config import get_settings
from app.models import User, UserSession
from app.problems import CONFLICT, UNAUTHORIZED, problem
from app.schemas import Credentials, SessionOut, UserOut

router = APIRouter(prefix="/v1/auth", tags=["accounts"])

INVALID_LOGIN = "incorrect e-mail or password"


def no_store(response: Response) -> None:
    """Credentials and account data must not be kept by browsers or proxies."""
    response.headers["Cache-Control"] = "no-store"


@router.post(
    "/register",
    status_code=201,
    response_model=UserOut,
    responses=CONFLICT,
    dependencies=[Depends(enforce_auth_rate_limit), Depends(no_store)],
)
def register(body: Credentials, sessions: Sessions):
    email = body.email.lower()
    try:
        check_policy(body.password, email)
    except WeakPasswordError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    with sessions() as session:
        user = User(email=email, password_hash=hash_password(body.password))
        session.add(user)
        try:
            session.commit()
        except IntegrityError:
            # Registration does reveal that an address is taken; without e-mail
            # verification that is unavoidable. The strict per-IP limit keeps it slow.
            raise HTTPException(status_code=409, detail="e-mail is already registered") from None
        return UserOut.model_validate(user)


@router.post(
    "/login",
    response_model=SessionOut,
    responses=UNAUTHORIZED,
    dependencies=[Depends(enforce_auth_rate_limit), Depends(no_store)],
)
def login(request: Request, body: Credentials, sessions: Sessions):
    """Exchange e-mail and password for a bearer session token.

    Unknown e-mail and wrong password give the same error in the same time. After
    repeated failures the account is locked for a while (OWASP API2).
    """
    settings = get_settings()
    now = datetime.now(UTC)
    with sessions() as session:
        user = session.scalar(select(User).where(User.email == body.email.lower()))
        valid = verify_password(user.password_hash if user else None, body.password)

        if user is None or not user.is_active:
            raise HTTPException(status_code=401, detail=INVALID_LOGIN)
        if user.locked_until and user.locked_until > now:
            # Same message: a lock must not confirm that the password was right.
            raise HTTPException(status_code=401, detail=INVALID_LOGIN)
        if not valid:
            # Counted after the answer has gone out: the write takes a few milliseconds
            # that an unknown e-mail does not, and the difference was measurable
            # (security/scenarios.sh, timing). The answer itself is the same 401.
            refused = problem(request, 401, INVALID_LOGIN)
            refused.background = BackgroundTask(count_failure, sessions, user.id, now)
            return refused

        # Parallel failures may have locked the account while this password was being
        # verified. Re-read the lock under a row lock: a request that passed the check
        # above must not clear a lock set after it, or parallel guesses would get past
        # the limit.
        locked_until = session.execute(
            select(User.locked_until).where(User.id == user.id).with_for_update()
        ).scalar_one()
        if locked_until and locked_until > datetime.now(UTC):
            raise HTTPException(status_code=401, detail=INVALID_LOGIN)
        session.execute(
            update(User).where(User.id == user.id).values(failed_logins=0, locked_until=None)
        )
        if needs_rehash(user.password_hash):
            user.password_hash = hash_password(body.password)

        token = new_session_token()
        expires_at = now + timedelta(hours=settings.session_hours)
        session.add(UserSession(user_id=user.id, token_hash=sha256(token), expires_at=expires_at))
        session.commit()
    return SessionOut(access_token=token, expires_at=expires_at)


def count_failure(sessions: sessionmaker[Session], user_id: int, now: datetime) -> None:
    with sessions() as session:
        record_failure(session, user_id, now)
        session.commit()


def record_failure(session: Session, user_id: int, now: datetime) -> None:
    """Count a failed login in one UPDATE, so parallel attempts cannot lose increments.

    Incrementing in Python (read, add one, write back) let 30 parallel wrong passwords
    leave the counter at 2. PostgreSQL serialises UPDATEs of the same row and each one
    sees the previous one's result, so the count is exact. Reaching the threshold locks
    the account and starts the count again.
    """
    settings = get_settings()
    reached = User.failed_logins + 1 >= settings.lockout_after_failures
    session.execute(
        update(User)
        .where(User.id == user_id)
        .values(
            failed_logins=case((reached, 0), else_=User.failed_logins + 1),
            locked_until=case(
                (reached, now + timedelta(minutes=settings.lockout_minutes)),
                else_=User.locked_until,
            ),
        )
    )


@router.post(
    "/logout",
    status_code=204,
    dependencies=[Depends(enforce_account_rate_limit), Depends(no_store)],
    responses=UNAUTHORIZED,
)
def logout(
    user: CurrentUser, sessions: Sessions, token_hash: Annotated[str, Depends(current_session_hash)]
):
    with sessions() as session:
        session.execute(
            update(UserSession)
            .where(UserSession.token_hash == token_hash, UserSession.user_id == user.id)
            .values(revoked_at=datetime.now(UTC))
        )
        session.commit()
    return Response(status_code=204)
