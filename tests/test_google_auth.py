"""Tests for the Google OAuth gateway."""

from unittest.mock import Mock, patch

import pytest

from grademate.gateways.google_auth import detect_user_role
from grademate.models.domain import Role


@patch("grademate.gateways.google_auth.build")
def test_detect_instructor_role(mock_build):
    classroom = mock_build.return_value

    classroom.courses().list().execute.return_value = {
        "courses": [{"id": "course-1"}],
    }

    role = detect_user_role(Mock())

    assert role is Role.INSTRUCTOR


@patch("grademate.gateways.google_auth.build")
def test_detect_student_role(mock_build):
    classroom = mock_build.return_value

    classroom.courses().list().execute.side_effect = [
        {},
        {"courses": [{"id": "course-2"}]},
    ]

    role = detect_user_role(Mock())

    assert role is Role.STUDENT


@patch("grademate.gateways.google_auth.build")
def test_no_classroom_membership(mock_build):
    classroom = mock_build.return_value

    classroom.courses().list().execute.side_effect = [
        {},
        {},
    ]

    with pytest.raises(
        ValueError,
        match="No active Google Classroom membership found.",
    ):
        detect_user_role(Mock())


@patch("grademate.gateways.google_auth.build")
def test_instructor_role_has_priority(mock_build):
    classroom = mock_build.return_value

    classroom.courses().list().execute.side_effect = [
        {"courses": [{"id": "teacher-course"}]},
        {"courses": [{"id": "student-course"}]},
    ]

    role = detect_user_role(Mock())

    assert role is Role.INSTRUCTOR
    assert classroom.courses().list().execute.call_count == 1