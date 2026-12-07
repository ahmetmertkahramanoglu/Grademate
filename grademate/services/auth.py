"""Authentication service for GradeMate."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from grademate.models.domain import Role, User


def get_user_by_google_id(
    session: Session,
    google_id: str,
) -> User | None:
    """Find an existing user by their Google account ID."""
    statement = select(User).where(User.google_id == google_id)
    return session.scalar(statement)


def get_or_create_user(
    session: Session,
    user_info: dict,
    role: Role,
) -> User:
    """Create a new user or update an existing user's profile."""
    user = get_user_by_google_id(
        session,
        user_info["google_id"],
    )

    if user is None:
        user = User(
            google_id=user_info["google_id"],
            email=user_info["email"],
            display_name=user_info["display_name"],
            role=role,
        )
        session.add(user)
    else:
        user.email = user_info["email"]
        user.display_name = user_info["display_name"]
        user.role = role

    session.flush()
    return user


def get_user_by_id(
    session: Session,
    user_id: int,
) -> User | None:
    """Find a user by their local database ID."""
    return session.get(User, user_id)