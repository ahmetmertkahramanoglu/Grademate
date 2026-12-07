"""Tests for local Google OAuth credential storage."""

import pytest
from google.oauth2.credentials import Credentials

from grademate.services import token_storage


@pytest.fixture
def token_dir(tmp_path, monkeypatch):
    directory = tmp_path / "tokens"

    monkeypatch.setattr(
        token_storage,
        "TOKEN_DIR",
        directory,
    )

    return directory


def make_credentials(token="test-access-token"):
    return Credentials(
        token=token,
        refresh_token="test-refresh-token",
        token_uri="https://oauth2.googleapis.com/token",
        client_id="test-client-id",
        client_secret="test-client-secret",
        scopes=["openid"],
    )


def test_get_token_path(token_dir):
    assert token_storage.get_token_path(1) == (
        token_dir / "user_1.json"
    )


@pytest.mark.parametrize(
    "invalid_id",
    [0, -1, "1", None, True, "../secret"],
)
def test_invalid_user_id(token_dir, invalid_id):
    with pytest.raises(ValueError):
        token_storage.get_token_path(invalid_id)


def test_save_credentials(token_dir):
    credentials = make_credentials()

    token_storage.save_credentials(1, credentials)

    assert token_dir.exists()
    assert (token_dir / "user_1.json").is_file()


def test_load_credentials(token_dir):
    credentials = make_credentials()

    token_storage.save_credentials(1, credentials)

    loaded = token_storage.load_credentials(1)

    assert loaded is not None
    assert loaded.token == credentials.token
    assert loaded.refresh_token == credentials.refresh_token
    assert loaded.client_id == credentials.client_id
    assert loaded.client_secret == credentials.client_secret
    assert loaded.scopes == credentials.scopes


def test_load_missing_credentials(token_dir):
    assert token_storage.load_credentials(1) is None


def test_credentials_are_separated_by_user(token_dir):
    first = make_credentials("first-user-token")
    second = make_credentials("second-user-token")

    token_storage.save_credentials(1, first)
    token_storage.save_credentials(2, second)

    assert token_storage.load_credentials(1).token == (
        "first-user-token"
    )

    assert token_storage.load_credentials(2).token == (
        "second-user-token"
    )


def test_update_existing_credentials(token_dir):
    original = make_credentials("original-token")
    updated = make_credentials("updated-token")

    token_storage.save_credentials(1, original)
    token_storage.save_credentials(1, updated)

    loaded = token_storage.load_credentials(1)

    assert loaded.token == "updated-token"


def test_delete_credentials(token_dir):
    token_storage.save_credentials(
        1,
        make_credentials(),
    )

    token_storage.delete_credentials(1)

    assert token_storage.load_credentials(1) is None
    assert not (token_dir / "user_1.json").exists()


def test_delete_missing_credentials(token_dir):
    token_storage.delete_credentials(1)

    assert token_storage.load_credentials(1) is None


def test_delete_does_not_affect_other_users(token_dir):
    token_storage.save_credentials(1, make_credentials())
    token_storage.save_credentials(2, make_credentials())

    token_storage.delete_credentials(1)

    assert token_storage.load_credentials(1) is None
    assert token_storage.load_credentials(2) is not None


def test_no_temporary_files_remain(token_dir):
    token_storage.save_credentials(1, make_credentials())

    assert list(token_dir.iterdir()) == [
        token_dir / "user_1.json"
    ]