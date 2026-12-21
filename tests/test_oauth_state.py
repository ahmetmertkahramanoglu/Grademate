"""Tests for the OAuth state storage service."""

from unittest.mock import patch

import pytest

from grademate.services.oauth_state import (
    STATE_TTL_SECONDS,
    OAuthStateStore,
)


@pytest.fixture
def store():
    return OAuthStateStore()


def test_save_and_consume_state(store):
    store.save("state-1", "verifier-1", "browser-1")

    pending = store.consume("state-1", "browser-1")

    assert pending is not None
    assert pending.code_verifier == "verifier-1"
    assert pending.browser_id == "browser-1"


def test_state_cannot_be_reused(store):
    store.save("state-1", "verifier-1", "browser-1")

    assert store.consume("state-1", "browser-1") is not None
    assert store.consume("state-1", "browser-1") is None


def test_invalid_state_is_rejected(store):
    assert store.consume("invalid-state", "browser-1") is None


def test_wrong_browser_is_rejected(store):
    store.save("state-1", "verifier-1", "browser-1")

    assert store.consume("state-1", "browser-2") is None
    assert store.consume("state-1", "browser-1") is not None


def test_expired_state_is_rejected(store):
    with patch(
        "grademate.services.oauth_state.monotonic",
        return_value=1000.0,
    ):
        store.save("state-1", "verifier-1", "browser-1")

    with patch(
        "grademate.services.oauth_state.monotonic",
        return_value=1000.0 + STATE_TTL_SECONDS + 1,
    ):
        assert store.consume("state-1", "browser-1") is None


def test_duplicate_state_is_rejected(store):
    store.save("state-1", "verifier-1", "browser-1")

    with pytest.raises(ValueError, match="OAuth state already exists"):
        store.save("state-1", "verifier-2", "browser-2")


@pytest.mark.parametrize(
    ("state", "verifier", "browser_id"),
    [
        ("", "verifier-1", "browser-1"),
        ("state-1", "", "browser-1"),
        ("state-1", "verifier-1", ""),
    ],
)
def test_missing_security_information(
    store,
    state,
    verifier,
    browser_id,
):
    with pytest.raises(ValueError, match="Missing OAuth security information"):
        store.save(state, verifier, browser_id)