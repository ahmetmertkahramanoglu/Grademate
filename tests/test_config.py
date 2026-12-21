"""Tests for the application settings and OAuth login URL."""

from dataclasses import replace

from grademate.config import Settings, load_settings


def make_settings() -> Settings:
    """Create settings without reading the local environment."""
    return Settings(
        google_client_secret_file="client_secret.json",
        public_base_url="http://localhost:8501",
        database_url="sqlite:///:memory:",
        llm_api_key="",
        sync_interval_minutes=10,
    )


def test_default_google_login_url():
    settings = make_settings()

    assert settings.google_login_url == "http://localhost:8502/login"


def test_public_google_login_url():
    settings = replace(
        make_settings(),
        public_base_url="https://demo.example.com",
        google_redirect_uri="https://demo.example.com/callback",
    )

    assert settings.google_login_url == "https://demo.example.com/login"


def test_google_login_url_preserves_port():
    settings = replace(
        make_settings(),
        google_redirect_uri="http://localhost:9000/callback",
    )

    assert settings.google_login_url == "http://localhost:9000/login"


def test_google_login_url_removes_query_and_fragment():
    settings = replace(
        make_settings(),
        google_redirect_uri="https://demo.example.com/callback?test=1#fragment",
    )

    assert settings.google_login_url == "https://demo.example.com/login"


def test_google_login_url_from_environment(monkeypatch):
    monkeypatch.setenv(
        "GOOGLE_REDIRECT_URI",
        "https://demo.example.com/callback",
    )
    monkeypatch.setenv(
        "PUBLIC_BASE_URL",
        "https://demo.example.com",
    )
    monkeypatch.setenv("SYNC_INTERVAL_MINUTES", "10")

    settings = load_settings()

    assert settings.google_login_url == "https://demo.example.com/login"
