"""Settings read from the environment (.env file locally)."""

import os
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    google_client_secret_file: str
    public_base_url: str
    database_url: str
    llm_api_key: str
    sync_interval_minutes: int
    google_redirect_uri: str = "http://localhost:8502/callback"
    llm_model: str = "gemini-3.5-flash-lite"

    @property
    def google_login_url(self) -> str:
        """Return the login endpoint on the OAuth callback origin."""
        redirect = urlsplit(self.google_redirect_uri)
        return urlunsplit(
            (redirect.scheme, redirect.netloc, "/login", "", "")
        )


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        google_client_secret_file=os.getenv("GOOGLE_CLIENT_SECRET_FILE", "client_secret.json"),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "http://localhost:8501").rstrip("/"),
        database_url=os.getenv("DATABASE_URL", "sqlite:///data/grademate.db"),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        sync_interval_minutes=int(os.getenv("SYNC_INTERVAL_MINUTES", "10")),
        google_redirect_uri=os.getenv(
            "GOOGLE_REDIRECT_URI",
            "http://localhost:8502/callback",
        ),
        llm_model=os.getenv("LLM_MODEL", "gemini-3.5-flash-lite"),
    )
