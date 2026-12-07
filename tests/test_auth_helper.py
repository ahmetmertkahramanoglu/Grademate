"""Tests for Streamlit authentication helpers."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.auth_helper import restore_login_from_handoff
from grademate.db import init_db, make_engine, make_session_factory, session_scope
from grademate.models.domain import Role, User
from grademate.services.session_handoff import HANDOFF_COOKIE, create_handoff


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


@pytest.fixture
def streamlit_mock(factory):
    with (
        patch("app.auth_helper.st") as mock_st,
        patch(
            "app.auth_helper.get_factory",
            return_value=factory,
        ),
    ):
        mock_st.session_state = {}
        mock_st.context = SimpleNamespace(cookies={})

        yield mock_st


def test_restore_valid_handoff(
    factory,
    user_id,
    streamlit_mock,
):
    with session_scope(factory) as session:
        token = create_handoff(session, user_id)

    streamlit_mock.context.cookies[HANDOFF_COOKIE] = token

    assert restore_login_from_handoff() is True
    assert streamlit_mock.session_state["user_id"] == user_id


def test_restore_without_cookie(streamlit_mock):
    assert restore_login_from_handoff() is False
    assert "user_id" not in streamlit_mock.session_state


def test_restore_invalid_handoff(streamlit_mock):
    streamlit_mock.context.cookies[HANDOFF_COOKIE] = "invalid-token"

    assert restore_login_from_handoff() is False
    assert "user_id" not in streamlit_mock.session_state


def test_existing_session_is_preserved(
    user_id,
    streamlit_mock,
):
    streamlit_mock.session_state["user_id"] = user_id

    assert restore_login_from_handoff() is True
    assert streamlit_mock.session_state["user_id"] == user_id


def test_consumed_handoff_cannot_restore_again(
    factory,
    user_id,
    streamlit_mock,
):
    with session_scope(factory) as session:
        token = create_handoff(session, user_id)

    streamlit_mock.context.cookies[HANDOFF_COOKIE] = token

    assert restore_login_from_handoff() is True

    streamlit_mock.session_state.clear()

    assert restore_login_from_handoff() is False
    assert "user_id" not in streamlit_mock.session_state


def test_expired_handoff_cannot_restore(
    factory,
    user_id,
    streamlit_mock,
):
    with patch(
        "grademate.services.session_handoff.time",
        return_value=1000,
    ):
        with session_scope(factory) as session:
            token = create_handoff(session, user_id)

    streamlit_mock.context.cookies[HANDOFF_COOKIE] = token

    with patch(
        "grademate.services.session_handoff.time",
        return_value=1061,
    ):
        assert restore_login_from_handoff() is False

    assert "user_id" not in streamlit_mock.session_state

def test_require_login_rejects_unauthenticated_user():
    from unittest.mock import patch

    from app.auth_helper import require_login

    with (
        patch(
            "app.auth_helper.get_current_user",
            return_value=None,
        ),
        patch("app.auth_helper.st") as mock_st,
    ):
        mock_st.stop.side_effect = RuntimeError("Access stopped")

        with pytest.raises(RuntimeError, match="Access stopped"):
            require_login()

        mock_st.warning.assert_called_once()
        mock_st.stop.assert_called_once()


def test_require_login_accepts_authenticated_user():
    from unittest.mock import patch

    from app.auth_helper import require_login

    user = {
        "id": 1,
        "role": Role.INSTRUCTOR,
    }

    with patch(
        "app.auth_helper.get_current_user",
        return_value=user,
    ):
        assert require_login() == user


@pytest.mark.parametrize(
    "role",
    [Role.INSTRUCTOR, Role.STUDENT],
)
def test_require_role_accepts_matching_role(role):
    from unittest.mock import patch

    from app.auth_helper import require_role

    user = {
        "id": 1,
        "role": role,
    }

    with patch(
        "app.auth_helper.require_login",
        return_value=user,
    ):
        assert require_role(role) == user


@pytest.mark.parametrize(
    "actual_role, required_role",
    [
        (Role.STUDENT, Role.INSTRUCTOR),
        (Role.INSTRUCTOR, Role.STUDENT),
    ],
)
def test_require_role_rejects_wrong_role(
    actual_role,
    required_role,
):
    from unittest.mock import patch

    from app.auth_helper import require_role

    user = {
        "id": 1,
        "role": actual_role,
    }

    with (
        patch(
            "app.auth_helper.require_login",
            return_value=user,
        ),
        patch("app.auth_helper.st") as mock_st,
    ):
        mock_st.stop.side_effect = RuntimeError("Access stopped")

        with pytest.raises(RuntimeError, match="Access stopped"):
            require_role(required_role)

        mock_st.error.assert_called_once()
        mock_st.stop.assert_called_once()