"""Temporary server-side storage for OAuth login requests."""

from dataclasses import dataclass
from secrets import compare_digest
from threading import Lock
from time import monotonic

STATE_TTL_SECONDS = 600


@dataclass(frozen=True)
class PendingOAuth:
    code_verifier: str
    browser_id: str
    expires_at: float


class OAuthStateStore:
    """Thread-safe storage for pending OAuth requests."""

    def __init__(self):
        self._states: dict[str, PendingOAuth] = {}
        self._lock = Lock()

    def _remove_expired(self) -> None:
        now = monotonic()

        expired = [
            state
            for state, pending in self._states.items()
            if pending.expires_at <= now
        ]

        for state in expired:
            del self._states[state]

    def save(
        self,
        state: str,
        code_verifier: str,
        browser_id: str,
    ) -> None:
        """Store a new OAuth request."""
        if not state or not code_verifier or not browser_id:
            raise ValueError("Missing OAuth security information.")

        with self._lock:
            self._remove_expired()

            if state in self._states:
                raise ValueError("OAuth state already exists.")

            self._states[state] = PendingOAuth(
                code_verifier=code_verifier,
                browser_id=browser_id,
                expires_at=monotonic() + STATE_TTL_SECONDS,
            )

    def consume(
        self,
        state: str,
        browser_id: str,
    ) -> PendingOAuth | None:
        """Validate and remove a pending OAuth request."""
        with self._lock:
            self._remove_expired()

            pending = self._states.get(state)

            if pending is None:
                return None

            if not compare_digest(pending.browser_id, browser_id):
                return None

            return self._states.pop(state)