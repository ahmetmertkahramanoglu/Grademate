"""HTTP endpoints for the Google OAuth login flow."""

from secrets import token_urlsafe

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse
from starlette.routing import Route

from grademate.config import load_settings
from grademate.db import (
    init_db,
    make_engine,
    make_session_factory,
    session_scope,
)
from grademate.gateways.google_auth import (
    create_flow,
    detect_user_role,
    exchange_code,
    get_authorization_url,
    get_user_info,
)
from grademate.services.auth import get_or_create_user
from grademate.services.oauth_state import (
    STATE_TTL_SECONDS,
    OAuthStateStore,
)
from grademate.services.session_handoff import (
    HANDOFF_COOKIE,
    HANDOFF_TTL_SECONDS,
    create_handoff,
)
from grademate.services.token_storage import save_credentials

BROWSER_COOKIE = "grademate_oauth_browser"

oauth_store = OAuthStateStore()
def register_authenticated_user(settings, user_info, role) -> int:
    """Save an authenticated user and return the local user ID."""
    engine = make_engine(settings.database_url)

    try:
        init_db(engine)
        factory = make_session_factory(engine)

        with session_scope(factory) as session:
            user = get_or_create_user(
                session,
                user_info,
                role,
            )
            user_id = user.id

        return user_id

    finally:
        engine.dispose()

def create_login_handoff(settings, user_id: int) -> str:
    """Create a handoff token for an authenticated user."""
    engine = make_engine(settings.database_url)

    try:
        init_db(engine)
        factory = make_session_factory(engine)

        with session_scope(factory) as session:
            token = create_handoff(session, user_id)

        return token

    finally:
        engine.dispose()


def login(request: Request):
    """Start a Google OAuth login request."""
    settings = load_settings()

    browser_id = token_urlsafe(32)

    flow = create_flow(settings)
    authorization_url, state = get_authorization_url(flow)

    oauth_store.save(
        state=state,
        code_verifier=flow.code_verifier,
        browser_id=browser_id,
    )

    response = RedirectResponse(authorization_url)

    response.set_cookie(
        key=BROWSER_COOKIE,
        value=browser_id,
        max_age=STATE_TTL_SECONDS,
        httponly=True,
        secure=settings.public_base_url.startswith("https://"),
        samesite="lax",
    )

    return response


def callback(request: Request):
    state = request.query_params.get("state")
    code = request.query_params.get("code")
    browser_id = request.cookies.get(BROWSER_COOKIE)

    if not state or not code or not browser_id:
        return PlainTextResponse(
            "Invalid OAuth callback.",
            status_code=400,
        )

    pending = oauth_store.consume(state, browser_id)

    if pending is None:
        return PlainTextResponse(
            "Invalid or expired OAuth request.",
            status_code=400,
        )

    settings = load_settings()

    try:
        flow = create_flow(
            settings,
            state=state,
            code_verifier=pending.code_verifier,
        )

        credentials = exchange_code(flow, code)
        user_info = get_user_info(credentials)
        role = detect_user_role(credentials)

        user_id = register_authenticated_user(
            settings,
            user_info,
            role,
        )

        if not credentials.refresh_token:
            raise ValueError("Google did not provide a refresh token.")

        save_credentials(user_id, credentials)

        handoff_token = create_login_handoff(
            settings,
            user_id,
        )

    except Exception:
        response = PlainTextResponse(
            "Google authentication failed.",
            status_code=400,
        )

    else:
        response = RedirectResponse(
            settings.public_base_url,
            status_code=303,
        )

        response.set_cookie(
            key=HANDOFF_COOKIE,
            value=handoff_token,
            max_age=HANDOFF_TTL_SECONDS,
            httponly=True,
            secure=settings.public_base_url.startswith("https://"),
            samesite="lax",
            path="/",
        )

    response.delete_cookie(BROWSER_COOKIE)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"

    return response


app = Starlette(
    routes=[
        Route("/login", login),
        Route("/callback", callback),
    ],
)