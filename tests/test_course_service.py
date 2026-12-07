"""Tests for Classroom course synchronization."""

from unittest.mock import Mock, patch

import pytest

from grademate.db import (
    init_db,
    make_engine,
    make_session_factory,
    session_scope,
)
from grademate.models.domain import Course, Role, User
from grademate.services.course_service import (
    fetch_instructor_courses,
    get_instructor_courses,
    sync_instructor_courses,
)


@pytest.fixture
def factory():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)

    yield make_session_factory(engine)

    engine.dispose()


def test_fetch_instructor_courses():
    credentials = Mock()
    credentials.valid = True

    expected = [
        {
            "classroom_course_id": "course-1",
            "name": "GradeMate Test Course",
            "section": "Team 5",
        }
    ]

    with (
        patch(
            "grademate.services.course_service.load_credentials",
            return_value=credentials,
        ),
        patch(
            "grademate.services.course_service.list_instructor_courses",
            return_value=expected,
        ) as mock_list,
        patch(
            "grademate.services.course_service.save_credentials",
        ) as mock_save,
    ):
        result = fetch_instructor_courses(1)

    assert result == expected
    mock_list.assert_called_once_with(credentials)
    mock_save.assert_called_once_with(1, credentials)


def test_fetch_without_credentials():
    with (
        patch(
            "grademate.services.course_service.load_credentials",
            return_value=None,
        ),
        pytest.raises(ValueError, match="Google credentials not found"),
    ):
        fetch_instructor_courses(1)


def test_sync_instructor_courses(factory):
    with session_scope(factory) as session:
        instructor = User(
            google_id="teacher-1",
            email="teacher@example.com",
            display_name="Teacher",
            role=Role.INSTRUCTOR,
        )

        session.add(instructor)
        session.flush()

        user_id = instructor.id

        data = [
            {
                "classroom_course_id": "course-1",
                "name": "GradeMate Test Course",
                "section": "Team 5",
            }
        ]

        sync_instructor_courses(session, user_id, data)
        sync_instructor_courses(session, user_id, data)

        courses = get_instructor_courses(session, user_id)

        assert len(courses) == 1
        assert courses[0].name == "GradeMate Test Course"
        assert instructor in courses[0].instructors

        course_id = courses[0].id

        sync_instructor_courses(session, user_id, [])

        assert get_instructor_courses(session, user_id) == []
        assert session.get(Course, course_id) is not None


def test_student_cannot_sync_instructor_courses(factory):
    with session_scope(factory) as session:
        student = User(
            google_id="student-1",
            email="student@example.com",
            display_name="Student",
            role=Role.STUDENT,
        )

        session.add(student)
        session.flush()

        with pytest.raises(PermissionError):
            sync_instructor_courses(
                session,
                student.id,
                [],
            )