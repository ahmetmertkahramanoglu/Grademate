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
    return _list_active_courses(credentials, teacherId="me")


def list_student_courses(
    credentials: Credentials,
) -> list[dict]:
    """Retrieve all active courses the authenticated user is a student in."""
    return _list_active_courses(credentials, studentId="me")


def _list_active_courses(
    credentials: Credentials,
    **membership: str,
) -> list[dict]:
    """Retrieve all active courses matching the membership filter."""
    classroom = create_classroom_client(credentials)

    courses = []
    page_token = None

    while True:
        response = (
            classroom.courses()
            .list(
                **membership,
                courseStates=["ACTIVE"],
                pageSize=100,
                pageToken=page_token,
            )
            .execute()
        )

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

    return (
        classroom.courses()
        .courseWork()
        .create(
            courseId=course_id,
            body=coursework,
        )
        .execute()
    )


def list_turned_in_submissions(
    credentials: Credentials,
    course_id: str,
    coursework_id: str,
) -> list[dict]:
    """Retrieve all turned-in submissions for an assignment."""
    classroom = create_classroom_client(credentials)

    submissions = []
    page_token = None

    while True:
        response = (
            classroom.courses()
            .courseWork()
            .studentSubmissions()
            .list(
                courseId=course_id,
                courseWorkId=coursework_id,
                states=["TURNED_IN"],
                pageSize=100,
                pageToken=page_token,
            )
            .execute()
        )

        submissions.extend(response.get("studentSubmissions", []))

        page_token = response.get("nextPageToken")

        if not page_token:
            break

    return submissions


def get_student_profile(
    credentials: Credentials,
    course_id: str,
    student_id: str,
) -> dict:
    """Retrieve a student's profile from a Classroom course."""
    classroom = create_classroom_client(credentials)

    response = (
        classroom.courses()
        .students()
        .get(
            courseId=course_id,
            userId=student_id,
        )
        .execute()
    )

    profile = response["profile"]

    return {
        "google_id": profile["id"],
        "display_name": profile["name"]["fullName"],
        "email": profile.get("emailAddress", ""),
    }


def get_submission(
    credentials: Credentials,
    course_id: str,
    coursework_id: str,
    submission_id: str,
) -> dict:
    """Retrieve a student submission from Google Classroom."""
    classroom = create_classroom_client(credentials)

    return (
        classroom.courses()
        .courseWork()
        .studentSubmissions()
        .get(
            courseId=course_id,
            courseWorkId=coursework_id,
            id=submission_id,
        )
        .execute()
    )


def patch_grade(
    credentials: Credentials,
    course_id: str,
    coursework_id: str,
    submission_id: str,
    grade: float,
) -> dict:
    """Write the approved grade to Google Classroom."""
    classroom = create_classroom_client(credentials)

    return (
        classroom.courses()
        .courseWork()
        .studentSubmissions()
        .patch(
            courseId=course_id,
            courseWorkId=coursework_id,
            id=submission_id,
            updateMask="draftGrade,assignedGrade",
            body={
                "draftGrade": grade,
                "assignedGrade": grade,
            },
        )
        .execute()
    )


def return_submission(
    credentials: Credentials,
    course_id: str,
    coursework_id: str,
    submission_id: str,
) -> dict:
    """Return a graded submission to the student."""
    classroom = create_classroom_client(credentials)

    return (
        classroom.courses()
        .courseWork()
        .studentSubmissions()
        .return_(
            courseId=course_id,
            courseWorkId=coursework_id,
            id=submission_id,
            body={},
        )
        .execute()
    )


def get_coursework(
    credentials: Credentials,
    course_id: str,
    coursework_id: str,
) -> dict:
    """Retrieve coursework details from Google Classroom."""
    classroom = create_classroom_client(credentials)

    return (
        classroom.courses()
        .courseWork()
        .get(
            courseId=course_id,
            id=coursework_id,
        )
        .execute()
    )
