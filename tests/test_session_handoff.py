"""Tests for the single-use session handoff service."""

from unittest.mock import patch

import pytest
from sqlalchemy import select

from grademate.db import init_db, make_engine, make_session_factory, session_scope
from grademate.models.domain import Role, SessionHandoff, User
from grademate.services.session_handoff import (
    HANDOFF_TTL_SECONDS,
    consume_handoff,
    create_handoff,
    hash_token,
)


@pytest.fixture
def factory():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def user_id(factory):
    with session_scope(factory) as session:
        user = User(
            google_id="google-123",
            email="teacher@example.com",
            display_name="Test Teacher",
            role=Role.INSTRUCTOR,
        )
        session.add(user)
        session.flush()

        return user.id


def test_create_handoff(factory, user_id):
    with session_scope(factory) as session:
        token = create_handoff(session, user_id)

        assert token

        handoff = session.scalars(
            select(SessionHandoff)
        ).one()

        assert handoff.user_id == user_id
        assert handoff.token_hash == hash_token(token)
        assert handoff.token_hash != token


def test_consume_valid_handoff(factory, user_id):
    with session_scope(factory) as session:
        token = create_handoff(session, user_id)

    with session_scope(factory) as session:
        result = consume_handoff(session, token)

        assert result == user_id

    with session_scope(factory) as session:
        assert session.scalars(
            select(SessionHandoff)
        ).first() is None


def test_handoff_cannot_be_reused(factory, user_id):
    with session_scope(factory) as session:
        token = create_handoff(session, user_id)

    with session_scope(factory) as session:
        assert consume_handoff(session, token) == user_id

    with session_scope(factory) as session:
        assert consume_handoff(session, token) is None


def test_invalid_handoff(factory):
    with session_scope(factory) as session:
        assert consume_handoff(session, "invalid-token") is None


def test_empty_handoff(factory):
    with session_scope(factory) as session:
        assert consume_handoff(session, "") is None


def test_expired_handoff(factory, user_id):
    with patch(
        "grademate.services.session_handoff.time",
        return_value=1000,
    ):
        with session_scope(factory) as session:
            token = create_handoff(session, user_id)

    with patch(
        "grademate.services.session_handoff.time",
        return_value=1000 + HANDOFF_TTL_SECONDS,
    ):
        with session_scope(factory) as session:
            assert consume_handoff(session, token) is None


def test_handoff_tokens_are_unique(factory, user_id):
    with session_scope(factory) as session:
        first_token = create_handoff(session, user_id)
        second_token = create_handoff(session, user_id)

        assert first_token != second_token


def test_expired_handoffs_are_removed(factory, user_id):
    with patch(
        "grademate.services.session_handoff.time",
        return_value=1000,
    ):
        with session_scope(factory) as session:
            old_token = create_handoff(session, user_id)

    with patch(
        "grademate.services.session_handoff.time",
        return_value=1000 + HANDOFF_TTL_SECONDS,
    ):
        with session_scope(factory) as session:
            new_token = create_handoff(session, user_id)

            handoffs = session.scalars(
                select(SessionHandoff)
            ).all()

            assert len(handoffs) == 1
            assert handoffs[0].token_hash == hash_token(new_token)
            assert handoffs[0].token_hash != hash_token(old_token)