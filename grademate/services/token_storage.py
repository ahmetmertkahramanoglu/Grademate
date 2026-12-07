"""Local storage for user-specific Google OAuth credentials."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from google.oauth2.credentials import Credentials

ROOT = Path(__file__).resolve().parents[2]
TOKEN_DIR = ROOT / "tokens"


def get_token_path(user_id: int) -> Path:
    """Return the credential file path for a user."""
    if type(user_id) is not int or user_id <= 0:
        raise ValueError("Invalid user ID.")

    return TOKEN_DIR / f"user_{user_id}.json"


def save_credentials(
    user_id: int,
    credentials: Credentials,
) -> None:
    """Save Google credentials to a local user-specific file."""
    path = get_token_path(user_id)

    TOKEN_DIR.mkdir(
        mode=0o700,
        parents=True,
        exist_ok=True,
    )

    temp_path = None

    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=TOKEN_DIR,
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(credentials.to_json())

        os.replace(temp_path, path)

    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def load_credentials(user_id: int) -> Credentials | None:
    """Load the stored Google credentials for a user."""
    path = get_token_path(user_id)

    if not path.exists():
        return None

    return Credentials.from_authorized_user_file(str(path))


def delete_credentials(user_id: int) -> None:
    """Remove locally stored credentials for a user."""
    path = get_token_path(user_id)
    path.unlink(missing_ok=True)