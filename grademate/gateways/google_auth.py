"""Google OAuth authentication gateway."""

from google.auth.transport.requests import Request
from google.oauth2 import id_token
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from grademate.config import Settings
from grademate.models.domain import Role

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.rosters.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.students",
    "https://www.googleapis.com/auth/drive.readonly",
]


def create_flow(
    settings: Settings,
    state: str | None = None,
    code_verifier: str | None = None,
) -> Flow:
    """Create a Google OAuth flow using the application settings."""
    return Flow.from_client_secrets_file(
        settings.google_client_secret_file,
        scopes=SCOPES,
        state=state,
        redirect_uri=settings.google_redirect_uri,
        code_verifier=code_verifier,
        autogenerate_code_verifier=code_verifier is None,
    )


def get_authorization_url(flow: Flow) -> tuple[str, str]:
    """Generate the Google sign-in URL and security state."""
    return flow.authorization_url(
        access_type="offline",
        prompt="consent",
    )


def exchange_code(
    flow: Flow,
    code: str,
):
    """Exchange an authorization code for Google credentials."""
    flow.fetch_token(code=code)
    return flow.credentials


def get_user_info(credentials) -> dict:
    """Verify the Google ID token and return the user's identity."""
    info = id_token.verify_oauth2_token(
        credentials.id_token,
        Request(),
        credentials.client_id,
    )

    if not info.get("email_verified"):
        raise ValueError("Google email address is not verified.")

    return {
        "google_id": info["sub"],
        "email": info["email"],
        "display_name": info.get("name", info["email"]),
    }


def detect_user_role(credentials) -> Role:
    """Determine the user's role using Google Classroom membership."""
    classroom = build(
        "classroom",
        "v1",
        credentials=credentials,
        cache_discovery=False,
    )

    teacher_courses = classroom.courses().list(
        teacherId="me",
        courseStates=["ACTIVE"],
        pageSize=1,
    ).execute()

    if teacher_courses.get("courses"):
        return Role.INSTRUCTOR

    student_courses = classroom.courses().list(
        studentId="me",
        courseStates=["ACTIVE"],
        pageSize=1,
    ).execute()

    if student_courses.get("courses"):
        return Role.STUDENT

    raise ValueError("No active Google Classroom membership found.")