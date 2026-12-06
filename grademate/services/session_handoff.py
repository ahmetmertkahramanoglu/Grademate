"""Single-use session handoff service."""

from hashlib import sha256
from secrets import token_urlsafe
from time import time

from sqlalchemy import delete
from sqlalchemy.orm import Session

from grademate.models.domain import SessionHandoff

HANDOFF_TTL_SECONDS = 60
HANDOFF_COOKIE = "grademate_session_handoff"


def hash_token(token: str) -> str:
    """Return the SHA-256 hash of a handoff token."""
    return sha256(token.encode("utf-8")).hexdigest()


def create_handoff(session: Session, user_id: int) -> str:
    """Create a short-lived, single-use handoff token."""
    now = int(time())

    session.execute(
        delete(SessionHandoff).where(
            SessionHandoff.expires_at <= now
        )
    )

    token = token_urlsafe(32)

    handoff = SessionHandoff(
        token_hash=hash_token(token),
        user_id=user_id,
        expires_at=now + HANDOFF_TTL_SECONDS,
    )

    session.add(handoff)
    session.flush()

    return token


def consume_handoff(
    session: Session,
    token: str,
) -> int | None:
    """Atomically consume a valid handoff token."""
    if not token:
        return None

    statement = (
        delete(SessionHandoff)
        .where(
            SessionHandoff.token_hash == hash_token(token),
            SessionHandoff.expires_at > int(time()),
        )
        .returning(SessionHandoff.user_id)
    )

    return session.execute(statement).scalar_one_or_none()