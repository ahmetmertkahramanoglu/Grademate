"""Shared authentication helpers for Streamlit pages."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from grademate.config import load_settings  # noqa: E402
from grademate.db import (  # noqa: E402
    init_db,
    make_engine,
    make_session_factory,
    session_scope,
)
from grademate.models.domain import Role  # noqa: E402
from grademate.services.auth import get_user_by_id  # noqa: E402
from grademate.services.oauth_state import OAuthStateStore  # noqa: E402
from grademate.services.session_handoff import (  # noqa: E402
    HANDOFF_COOKIE,
    consume_handoff,
)


@st.cache_resource
def get_factory():
    """Create a shared database session factory."""
    settings = load_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    return make_session_factory(engine)


@st.cache_resource
def get_oauth_store() -> OAuthStateStore:
    """Create a shared OAuth state store."""
    return OAuthStateStore()

def restore_login_from_handoff() -> bool:
    """Start a Streamlit session using a single-use handoff token."""
    if st.session_state.get("user_id") is not None:
        return True

    token = st.context.cookies.get(HANDOFF_COOKIE)

    if not token:
        return False

    with session_scope(get_factory()) as session:
        user_id = consume_handoff(session, token)

        if user_id is None:
            return False

        user = get_user_by_id(session, user_id)

        if user is None:
            return False

    st.session_state["user_id"] = user_id

    return True

def get_current_user() -> dict | None:
    restore_login_from_handoff()

    user_id = st.session_state.get("user_id")

    if user_id is None:
        return None

    with session_scope(get_factory()) as session:
        user = get_user_by_id(session, user_id)

        if user is None:
            return None

        return {
            "id": user.id,
            "google_id": user.google_id,
            "email": user.email,
            "display_name": user.display_name,
            "role": user.role,
        }


def require_login() -> dict:
    """Prevent unauthenticated access to protected pages."""
    user = get_current_user()

    if user is None:
        st.warning("Please sign in with Google first.")
        st.stop()

    return user


def require_role(role: Role) -> dict:
    """Prevent access by users without the required role."""
    user = require_login()

    if user["role"] is not role:
        st.error("You do not have permission to access this page.")
        st.stop()

    return user


def show_class_role(user: dict, class_name: str, role: Role) -> None:
    """Show in the sidebar which role the user has in the selected class."""
    with st.sidebar:
        st.subheader("Account")
        st.write(user["display_name"])
        st.caption(f"Class: {class_name}")
        st.write(f"Role: {role.value.title()}")


def logout() -> None:
    """Clear the current Streamlit session."""
    st.session_state.clear()
    st.query_params.clear()
    st.rerun()