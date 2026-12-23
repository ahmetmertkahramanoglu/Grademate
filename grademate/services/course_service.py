"""Service for synchronizing Google Classroom courses."""

from collections.abc import Callable

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from grademate.gateways.classroom import list_instructor_courses, list_student_courses
from grademate.models.domain import Course, Role, User
from grademate.services.token_storage import (
    load_credentials,
    save_credentials,
)


def fetch_instructor_courses(user_id: int) -> list[dict]:
    """Fetch the active courses the user teaches."""
    return _fetch_courses(user_id, list_instructor_courses)


def fetch_student_courses(user_id: int) -> list[dict]:
    """Fetch the active courses the user is a student in."""
    return _fetch_courses(user_id, list_student_courses)


def _fetch_courses(
    user_id: int,
    list_courses: Callable[[Credentials], list[dict]],
) -> list[dict]:
    """Fetch active Classroom courses using stored credentials."""
    credentials = load_credentials(user_id)

    if credentials is None:
        raise ValueError("Google credentials not found. Please sign in again.")

    if not credentials.valid:
        if not credentials.refresh_token:
            raise ValueError("Google session expired. Please sign in again.")

        credentials.refresh(Request())
        save_credentials(user_id, credentials)

    courses = list_courses(credentials)

    save_credentials(user_id, credentials)

    return courses


def sync_instructor_courses(
    session: Session,
    user_id: int,
    classroom_courses: list[dict],
) -> list[Course]:
    """Synchronize Classroom courses and instructor memberships."""
    instructor = session.get(User, user_id)

    if instructor is None:
        raise ValueError("User not found.")

    if instructor.role is not Role.INSTRUCTOR:
        raise PermissionError("Only instructors can synchronize courses.")

    active_course_ids = {
        item["classroom_course_id"]
        for item in classroom_courses
    }

    synchronized_courses = []

    for item in classroom_courses:
        course = session.scalar(
            select(Course).where(
                Course.classroom_course_id
                == item["classroom_course_id"]
            )
        )

        if course is None:
            course = Course(
                classroom_course_id=item["classroom_course_id"],
                name=item["name"],
                section=item.get("section", ""),
            )
            session.add(course)

        else:
            course.name = item["name"]
            course.section = item.get("section", "")

        if instructor not in course.instructors:
            course.instructors.append(instructor)

        synchronized_courses.append(course)

    for course in list(instructor.courses):
        if course.classroom_course_id.startswith("demo-course"):
            continue

        if course.classroom_course_id not in active_course_ids:
            instructor.courses.remove(course)

    session.flush()

    return synchronized_courses


def get_instructor_courses(
    session: Session,
    user_id: int,
) -> list[Course]:
    """Return courses assigned to the specified instructor."""
    return list(
        session.scalars(
            select(Course)
            .where(
                Course.instructors.any(
                    (User.id == user_id)
                    & (User.role == Role.INSTRUCTOR)
                )
            )
            .order_by(Course.name, Course.id)
        ).all()
    )