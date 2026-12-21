"""Tests for the authentication service."""

import pytest
from sqlalchemy import select

from grademate.db import init_db, make_engine, make_session_factory, session_scope
from grademate.models.domain import Role, User
from grademate.services.auth import (
    get_or_create_user,
    get_user_by_google_id,
    get_user_by_id,
)


@pytest.fixture
def factory():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def user_info():
    return {
        "google_id": "google-123",
        "email": "student@example.com",
        "display_name": "Test Student",
    }


def test_create_new_user(factory, user_info):
    with session_scope(factory) as s:
        user = get_or_create_user(s, user_info, Role.STUDENT)

        assert user.id is not None
        assert user.google_id == user_info["google_id"]
        assert user.email == user_info["email"]
        assert user.display_name == user_info["display_name"]
        assert user.role is Role.STUDENT

    with session_scope(factory) as s:
        user = s.scalars(select(User)).one()
        assert user.google_id == user_info["google_id"]


def test_existing_user_is_not_duplicated(factory, user_info):
    with session_scope(factory) as s:
        first_user = get_or_create_user(s, user_info, Role.STUDENT)
        first_id = first_user.id

    with session_scope(factory) as s:
        second_user = get_or_create_user(s, user_info, Role.STUDENT)

        assert second_user.id == first_id
        assert len(s.scalars(select(User)).all()) == 1


def test_user_profile_is_updated(factory, user_info):
    with session_scope(factory) as s:
        get_or_create_user(s, user_info, Role.STUDENT)

    updated_info = {
        **user_info,
        "email": "updated@example.com",
        "display_name": "Updated Student",
    }

    with session_scope(factory) as s:
        get_or_create_user(s, updated_info, Role.STUDENT)

    with session_scope(factory) as s:
        user = get_user_by_google_id(s, user_info["google_id"])

        assert user is not None
        assert user.email == updated_info["email"]
        assert user.display_name == updated_info["display_name"]


@pytest.mark.parametrize(
    "old_role, new_role",
    [
        (Role.STUDENT, Role.INSTRUCTOR),
        (Role.INSTRUCTOR, Role.STUDENT),
    ],
)
def test_existing_user_role_is_updated(
    factory, user_info, old_role, new_role
):
    with session_scope(factory) as s:
        get_or_create_user(s, user_info, old_role)

    with session_scope(factory) as s:
        user = get_or_create_user(s, user_info, new_role)

        assert user.role is new_role

    with session_scope(factory) as s:
        user = get_user_by_google_id(s, user_info["google_id"])

        assert user is not None
        assert user.role is new_role


def test_get_user_by_id(factory, user_info):
    with session_scope(factory) as s:
        user = get_or_create_user(s, user_info, Role.STUDENT)
        user_id = user.id

    with session_scope(factory) as s:
        user = get_user_by_id(s, user_id)

        assert user is not None
        assert user.google_id == user_info["google_id"]


def test_get_nonexistent_user(factory):
    with session_scope(factory) as s:
        assert get_user_by_google_id(s, "unknown-google-id") is None
        assert get_user_by_id(s, 999) is None