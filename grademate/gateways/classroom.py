"""Google Classroom API gateway."""

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def create_classroom_client(credentials: Credentials):
    """Create an authenticated Google Classroom API client."""
    return build(
        "classroom",
        "v1",
        credentials=credentials,
        cache_discovery=False,
    )


def list_instructor_courses(
    credentials: Credentials,
) -> list[dict]:
    """Retrieve all active courses taught by the authenticated user."""
    classroom = create_classroom_client(credentials)

    courses = []
    page_token = None

    while True:
        response = classroom.courses().list(
            teacherId="me",
            courseStates=["ACTIVE"],
            pageSize=100,
            pageToken=page_token,
        ).execute()

        for course in response.get("courses", []):
            courses.append(
                {
                    "classroom_course_id": course["id"],
                    "name": course["name"],
                    "section": course.get("section", ""),
                }
            )

        page_token = response.get("nextPageToken")

        if not page_token:
            break

    return courses


def create_coursework(
    credentials: Credentials,
    course_id: str,
    coursework: dict,
) -> dict:
    """Create coursework in the selected Google Classroom course."""
    classroom = create_classroom_client(credentials)

    return classroom.courses().courseWork().create(
        courseId=course_id,
        body=coursework,
    ).execute()