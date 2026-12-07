"""Tests for assignment publishing to Google Classroom."""

from datetime import datetime
from unittest.mock import Mock, patch

import pytest

from grademate.db import (
    init_db,
    make_engine,
    make_session_factory,
    session_scope,
)
from grademate.models.domain import (
    Assignment,
    AssignmentStatus,
    Course,
    Role,
    RubricCriterion,
    TestCase,
    User,
)
from grademate.services.assignment_service import AssignmentService


@pytest.fixture
def factory():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)

    yield make_session_factory(engine)

    engine.dispose()


@pytest.fixture
def sample_data(factory):
    with session_scope(factory) as session:
        instructor = User(
            google_id="teacher-1",
            email="teacher@example.com",
            display_name="Teacher",
            role=Role.INSTRUCTOR,
        )

        student = User(
            google_id="student-1",
            email="student@example.com",
            display_name="Student",
            role=Role.STUDENT,
        )

        other_instructor = User(
            google_id="teacher-2",
            email="other@example.com",
            display_name="Other Teacher",
            role=Role.INSTRUCTOR,
        )

        course = Course(
            classroom_course_id="course-1",
            name="Programming 101",
            instructors=[instructor],
        )

        assignment = Assignment(
            course=course,
            title="Factorial",
            description="Write a factorial program.",
            due_at=datetime(2026, 12, 15, 23, 59),
            max_points=100,
            criteria=[
                RubricCriterion(
                    name="Correctness",
                    max_points=70,
                    position=0,
                ),
                RubricCriterion(
                    name="Readability",
                    max_points=30,
                    position=1,
                ),
            ],
            test_cases=[
                TestCase(
                    input="5\n",
                    expected_output="120\n",
                )
            ],
        )

        session.add_all([instructor, student, other_instructor, course, assignment])
        session.flush()

        return {
            "instructor_id": instructor.id,
            "student_id": student.id,
            "other_instructor_id": other_instructor.id,
            "assignment_id": assignment.id,
            "course_id": course.id,
        }


@pytest.fixture
def classroom_mocks():
    credentials = Mock()
    credentials.valid = True

    with (
        patch(
            "grademate.services.assignment_service.load_credentials",
            return_value=credentials,
        ) as mock_load,
        patch(
            "grademate.services.assignment_service.save_credentials",
        ) as mock_save,
        patch(
            "grademate.services.assignment_service.create_coursework",
            return_value={"id": "coursework-1"},
        ) as mock_create,
        patch(
            "grademate.services.assignment_service.load_settings",
            return_value=Mock(public_base_url="https://grademate.example.com"),
        ),
    ):
        yield {
            "credentials": credentials,
            "load": mock_load,
            "save": mock_save,
            "create": mock_create,
        }


def test_publish_assignment(factory, sample_data, classroom_mocks):
    with session_scope(factory) as session:
        service = AssignmentService(session)

        assignment = service.publish(
            assignment_id=sample_data["assignment_id"],
            user_id=sample_data["instructor_id"],
        )

        assert assignment.status is AssignmentStatus.PUBLISHED
        assert assignment.classroom_coursework_id == "coursework-1"

    with session_scope(factory) as session:
        assignment = session.get(
            Assignment,
            sample_data["assignment_id"],
        )

        assert assignment.status is AssignmentStatus.PUBLISHED
        assert assignment.classroom_coursework_id == "coursework-1"
        assert assignment.description == "Write a factorial program."

    classroom_mocks["load"].assert_called_once_with(sample_data["instructor_id"])

    classroom_mocks["create"].assert_called_once_with(
        classroom_mocks["credentials"],
        "course-1",
        {
            "title": "Factorial",
            "description": (
                "Write a factorial program.\n\n"
                "Your feedback: https://grademate.example.com/Feedback"
            ),
            "workType": "ASSIGNMENT",
            "state": "PUBLISHED",
            "maxPoints": 100,
            "dueDate": {
                "year": 2026,
                "month": 12,
                "day": 15,
            },
            "dueTime": {
                "hours": 20,
                "minutes": 59,
                "seconds": 0,
            },
        },
    )


def test_student_cannot_publish(factory, sample_data, classroom_mocks):
    with session_scope(factory) as session:
        service = AssignmentService(session)

        with pytest.raises(PermissionError, match="Only instructors"):
            service.publish(
                assignment_id=sample_data["assignment_id"],
                user_id=sample_data["student_id"],
            )

    classroom_mocks["load"].assert_not_called()
    classroom_mocks["create"].assert_not_called()


def test_unauthorized_instructor_cannot_publish(factory, sample_data, classroom_mocks):
    with session_scope(factory) as session:
        service = AssignmentService(session)

        with pytest.raises(ValueError, match="access denied"):
            service.publish(
                assignment_id=sample_data["assignment_id"],
                user_id=sample_data["other_instructor_id"],
            )

    classroom_mocks["load"].assert_not_called()
    classroom_mocks["create"].assert_not_called()


def test_invalid_rubric_cannot_publish(factory, sample_data, classroom_mocks):
    with session_scope(factory) as session:
        assignment = session.get(
            Assignment,
            sample_data["assignment_id"],
        )

        assignment.max_points = 120

        service = AssignmentService(session)

        with pytest.raises(
            ValueError,
            match="Point difference: 20",
        ):
            service.publish(
                assignment_id=assignment.id,
                user_id=sample_data["instructor_id"],
            )

        assert assignment.status is AssignmentStatus.DRAFT
        assert assignment.classroom_coursework_id is None

    classroom_mocks["load"].assert_not_called()
    classroom_mocks["create"].assert_not_called()


def test_published_assignment_cannot_be_published_again(factory, sample_data, classroom_mocks):
    with session_scope(factory) as session:
        service = AssignmentService(session)

        service.publish(
            assignment_id=sample_data["assignment_id"],
            user_id=sample_data["instructor_id"],
        )

    with session_scope(factory) as session:
        service = AssignmentService(session)

        with pytest.raises(ValueError, match="Only draft assignments"):
            service.publish(
                assignment_id=sample_data["assignment_id"],
                user_id=sample_data["instructor_id"],
            )

    classroom_mocks["create"].assert_called_once()


def test_demo_assignment_cannot_publish(factory, sample_data, classroom_mocks):
    with session_scope(factory) as session:
        course = session.get(
            Course,
            sample_data["course_id"],
        )

        course.classroom_course_id = "demo-course-1"

        service = AssignmentService(session)

        with pytest.raises(
            ValueError,
            match="Demo course assignments cannot be published",
        ):
            service.publish(
                assignment_id=sample_data["assignment_id"],
                user_id=sample_data["instructor_id"],
            )

    classroom_mocks["load"].assert_not_called()
    classroom_mocks["create"].assert_not_called()


def test_publish_without_credentials(factory, sample_data, classroom_mocks):
    classroom_mocks["load"].return_value = None

    with session_scope(factory) as session:
        service = AssignmentService(session)

        with pytest.raises(
            ValueError,
            match="Google credentials not found",
        ):
            service.publish(
                assignment_id=sample_data["assignment_id"],
                user_id=sample_data["instructor_id"],
            )

    classroom_mocks["create"].assert_not_called()


def test_publish_refreshes_expired_credentials(factory, sample_data, classroom_mocks):
    credentials = classroom_mocks["credentials"]
    credentials.valid = False
    credentials.refresh_token = "test-refresh-token"

    with session_scope(factory) as session:
        service = AssignmentService(session)

        assignment = service.publish(
            assignment_id=sample_data["assignment_id"],
            user_id=sample_data["instructor_id"],
        )

        assert assignment.status is AssignmentStatus.PUBLISHED

    credentials.refresh.assert_called_once()

    classroom_mocks["save"].assert_called_once_with(
        sample_data["instructor_id"],
        credentials,
    )

    classroom_mocks["create"].assert_called_once()


def test_expired_credentials_without_refresh_token(factory, sample_data, classroom_mocks):
    credentials = classroom_mocks["credentials"]
    credentials.valid = False
    credentials.refresh_token = None

    with session_scope(factory) as session:
        service = AssignmentService(session)

        with pytest.raises(
            ValueError,
            match="Google session expired",
        ):
            service.publish(
                assignment_id=sample_data["assignment_id"],
                user_id=sample_data["instructor_id"],
            )

    credentials.refresh.assert_not_called()
    classroom_mocks["save"].assert_not_called()
    classroom_mocks["create"].assert_not_called()


def test_api_error_keeps_assignment_draft(factory, sample_data, classroom_mocks):
    classroom_mocks["create"].side_effect = RuntimeError("Classroom API error")

    with pytest.raises(RuntimeError, match="Classroom API error"):
        with session_scope(factory) as session:
            service = AssignmentService(session)

            service.publish(
                assignment_id=sample_data["assignment_id"],
                user_id=sample_data["instructor_id"],
            )

    with session_scope(factory) as session:
        assignment = session.get(
            Assignment,
            sample_data["assignment_id"],
        )

        assert assignment.status is AssignmentStatus.DRAFT
        assert assignment.classroom_coursework_id is None

    classroom_mocks["create"].assert_called_once()


def test_missing_classroom_id_keeps_assignment_draft(factory, sample_data, classroom_mocks):
    classroom_mocks["create"].return_value = {}

    with pytest.raises(
        RuntimeError,
        match="Classroom did not return a coursework ID",
    ):
        with session_scope(factory) as session:
            service = AssignmentService(session)

            service.publish(
                assignment_id=sample_data["assignment_id"],
                user_id=sample_data["instructor_id"],
            )

    with session_scope(factory) as session:
        assignment = session.get(
            Assignment,
            sample_data["assignment_id"],
        )

        assert assignment.status is AssignmentStatus.DRAFT
        assert assignment.classroom_coursework_id is None


def test_publish_without_due_date(factory, sample_data, classroom_mocks):
    with session_scope(factory) as session:
        assignment = session.get(
            Assignment,
            sample_data["assignment_id"],
        )

        assignment.due_at = None

        service = AssignmentService(session)

        service.publish(
            assignment_id=assignment.id,
            user_id=sample_data["instructor_id"],
        )

    payload = classroom_mocks["create"].call_args.args[2]

    assert "dueDate" not in payload
    assert "dueTime" not in payload


def test_due_date_utc_day_rollover(factory, sample_data, classroom_mocks):
    with session_scope(factory) as session:
        assignment = session.get(
            Assignment,
            sample_data["assignment_id"],
        )

        assignment.due_at = datetime(2026, 12, 15, 1, 30)

        service = AssignmentService(session)

        service.publish(
            assignment_id=assignment.id,
            user_id=sample_data["instructor_id"],
        )

    payload = classroom_mocks["create"].call_args.args[2]

    assert payload["dueDate"] == {
        "year": 2026,
        "month": 12,
        "day": 14,
    }

    assert payload["dueTime"] == {
        "hours": 22,
        "minutes": 30,
        "seconds": 0,
    }
