"""Tests for the OAuth callback HTTP endpoints."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

from grademate.models.domain import Role
from grademate.services.oauth_callback import BROWSER_COOKIE, app
from grademate.services.oauth_state import OAuthStateStore
from grademate.services.session_handoff import (
    HANDOFF_COOKIE,
    HANDOFF_TTL_SECONDS,
)


@pytest.fixture
def store():
    with patch(
        "grademate.services.oauth_callback.oauth_store",
        OAuthStateStore(),
    ) as mock_store:
        yield mock_store


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_callback_missing_parameters(client):
    response = client.get("/callback")

    assert response.status_code == 400
    assert response.text == "Invalid OAuth callback."


def test_callback_missing_browser_cookie(client):
    response = client.get(
        "/callback",
        params={"state": "state-1", "code": "code-1"},
    )

    assert response.status_code == 400


def test_callback_invalid_state(client, store):
    client.cookies.set(BROWSER_COOKIE, "browser-1")

    response = client.get(
        "/callback",
        params={"state": "invalid-state", "code": "code-1"},
    )

    assert response.status_code == 400
    assert response.text == "Invalid or expired OAuth request."


def test_callback_wrong_browser(client, store):
    store.save("state-1", "verifier-1", "browser-1")
    client.cookies.set(BROWSER_COOKIE, "browser-2")

    response = client.get(
        "/callback",
        params={"state": "state-1", "code": "code-1"},
    )

    assert response.status_code == 400
    assert store.consume("state-1", "browser-1") is not None


def test_login_creates_secure_cookie(client, store):
    settings = SimpleNamespace(
        public_base_url="https://grademate.example.com",
    )

    flow = SimpleNamespace(code_verifier="verifier-1")

    with (
        patch(
            "grademate.services.oauth_callback.load_settings",
            return_value=settings,
        ),
        patch(
            "grademate.services.oauth_callback.create_flow",
            return_value=flow,
        ),
        patch(
            "grademate.services.oauth_callback.get_authorization_url",
            return_value=(
                "https://accounts.google.com/example",
                "state-1",
            ),
        ),
    ):
        response = client.get(
            "/login",
            follow_redirects=False,
        )

    assert response.status_code == 307

    cookie = response.headers["set-cookie"].lower()

    assert BROWSER_COOKIE in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "secure" in cookie
    assert "max-age=600" in cookie


def test_successful_callback(client, store):
    store.save("state-1", "verifier-1", "browser-1")
    client.cookies.set(BROWSER_COOKIE, "browser-1")

    settings = SimpleNamespace(
        public_base_url="http://localhost:8501",
    )

    credentials = SimpleNamespace(
        refresh_token="test-refresh-token",
    )

    user_info = {
        "google_id": "google-123",
        "email": "teacher@example.com",
        "display_name": "Test Teacher",
    }

    with (
        patch(
            "grademate.services.oauth_callback.load_settings",
            return_value=settings,
        ),
        patch(
            "grademate.services.oauth_callback.create_flow",
        ) as mock_flow,
        patch(
            "grademate.services.oauth_callback.exchange_code",
            return_value=credentials,
        ) as mock_exchange,
        patch(
            "grademate.services.oauth_callback.get_user_info",
            return_value=user_info,
        ) as mock_user_info,
        patch(
            "grademate.services.oauth_callback.detect_user_role",
            return_value=Role.INSTRUCTOR,
        ) as mock_role,
        patch(
            "grademate.services.oauth_callback.register_authenticated_user",
            return_value=1,
        ) as mock_register,
        patch(
            "grademate.services.oauth_callback.save_credentials",
        ) as mock_save,
        patch(
            "grademate.services.oauth_callback.create_login_handoff",
            return_value="test-handoff-token",
        ) as mock_handoff,
    ):
        response = client.get(
            "/callback",
            params={"state": "state-1", "code": "code-1"},
            follow_redirects=False,
        )

    assert response.status_code == 303
    assert response.headers["location"] == settings.public_base_url
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"

    assert response.cookies.get(HANDOFF_COOKIE) == "test-handoff-token"

    cookie_header = next(
        header
        for header in response.headers.get_list("set-cookie")
        if header.startswith(f"{HANDOFF_COOKIE}=")
    )

    assert "httponly" in cookie_header.lower()
    assert "samesite=lax" in cookie_header.lower()
    assert f"Max-Age={HANDOFF_TTL_SECONDS}" in cookie_header

    assert mock_flow.call_args.kwargs["state"] == "state-1"
    assert mock_flow.call_args.kwargs["code_verifier"] == "verifier-1"

    mock_exchange.assert_called_once_with(
        mock_flow.return_value,
        "code-1",
    )

    mock_user_info.assert_called_once_with(credentials)
    mock_role.assert_called_once_with(credentials)

    mock_register.assert_called_once_with(
        settings,
        user_info,
        Role.INSTRUCTOR,
    )

    mock_save.assert_called_once_with(1, credentials)
    mock_handoff.assert_called_once_with(settings, 1)

    assert store.consume("state-1", "browser-1") is None


def test_failed_token_exchange(client, store):
    store.save("state-1", "verifier-1", "browser-1")
    client.cookies.set(BROWSER_COOKIE, "browser-1")

    with (
        patch(
            "grademate.services.oauth_callback.create_flow",
        ),
        patch(
            "grademate.services.oauth_callback.exchange_code",
            side_effect=ValueError("Invalid authorization code"),
        ),
    ):
        response = client.get(
            "/callback",
            params={"state": "state-1", "code": "invalid-code"},
        )

    assert response.status_code == 400
    assert response.text == "Google authentication failed."
    assert store.consume("state-1", "browser-1") is None


def test_register_authenticated_user(tmp_path):
    from grademate.db import (
        make_engine,
        make_session_factory,
        session_scope,
    )
    from grademate.services.auth import get_user_by_id
    from grademate.services.oauth_callback import (
        register_authenticated_user,
    )

    settings = SimpleNamespace(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
    )

    user_info = {
        "google_id": "google-123",
        "email": "teacher@example.com",
        "display_name": "Test Teacher",
    }

    user_id = register_authenticated_user(
        settings,
        user_info,
        Role.INSTRUCTOR,
    )

    engine = make_engine(settings.database_url)

    try:
        factory = make_session_factory(engine)

        with session_scope(factory) as session:
            user = get_user_by_id(session, user_id)

            assert user is not None
            assert user.google_id == user_info["google_id"]
            assert user.email == user_info["email"]
            assert user.display_name == user_info["display_name"]
            assert user.role is Role.INSTRUCTOR

    finally:
        engine.dispose()


def test_create_login_handoff(tmp_path):
    from grademate.db import (
        make_engine,
        make_session_factory,
        session_scope,
    )
    from grademate.services.oauth_callback import (
        create_login_handoff,
        register_authenticated_user,
    )
    from grademate.services.session_handoff import consume_handoff

    settings = SimpleNamespace(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
    )

    user_info = {
        "google_id": "google-123",
        "email": "teacher@example.com",
        "display_name": "Test Teacher",
    }

    user_id = register_authenticated_user(
        settings,
        user_info,
        Role.INSTRUCTOR,
    )

    token = create_login_handoff(settings, user_id)

    engine = make_engine(settings.database_url)

    try:
        factory = make_session_factory(engine)

        with session_scope(factory) as session:
            assert consume_handoff(session, token) == user_id

        with session_scope(factory) as session:
            assert consume_handoff(session, token) is None

    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "refresh_token, storage_error",
    [
        (None, None),
        ("test-refresh-token", OSError("Storage failed")),
    ],
)
def test_callback_rejects_invalid_token_storage(
    client,
    store,
    refresh_token,
    storage_error,
):
    store.save("state-1", "verifier-1", "browser-1")
    client.cookies.set(BROWSER_COOKIE, "browser-1")

    settings = SimpleNamespace(
        public_base_url="http://localhost:8501",
    )

    credentials = SimpleNamespace(
        refresh_token=refresh_token,
    )

    user_info = {
        "google_id": "google-123",
        "email": "teacher@example.com",
        "display_name": "Test Teacher",
    }

    with (
        patch(
            "grademate.services.oauth_callback.load_settings",
            return_value=settings,
        ),
        patch(
            "grademate.services.oauth_callback.create_flow",
        ),
        patch(
            "grademate.services.oauth_callback.exchange_code",
            return_value=credentials,
        ),
        patch(
            "grademate.services.oauth_callback.get_user_info",
            return_value=user_info,
        ),
        patch(
            "grademate.services.oauth_callback.detect_user_role",
            return_value=Role.INSTRUCTOR,
        ),
        patch(
            "grademate.services.oauth_callback.register_authenticated_user",
            return_value=1,
        ),
        patch(
            "grademate.services.oauth_callback.save_credentials",
            side_effect=storage_error,
        ) as mock_save,
        patch(
            "grademate.services.oauth_callback.create_login_handoff",
        ) as mock_handoff,
    ):
        response = client.get(
            "/callback",
            params={"state": "state-1", "code": "code-1"},
            follow_redirects=False,
        )

    assert response.status_code == 400
    assert response.text == "Google authentication failed."
    assert response.cookies.get(HANDOFF_COOKIE) is None

    mock_handoff.assert_not_called()

    if refresh_token is None:
        mock_save.assert_not_called()
    else:
        mock_save.assert_called_once_with(1, credentials)

    assert store.consume("state-1", "browser-1") is None