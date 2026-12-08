"""Tests for the Google Classroom gateway."""

from unittest.mock import Mock, patch

import pytest

from grademate.gateways.classroom import (
    create_classroom_client,
    create_coursework,
    get_student_profile,
    list_instructor_courses,
    list_turned_in_submissions,
)


def test_create_classroom_client():
    credentials = Mock()

    with patch(
        "grademate.gateways.classroom.build",
    ) as mock_build:
        client = create_classroom_client(credentials)

    mock_build.assert_called_once_with(
        "classroom",
        "v1",
        credentials=credentials,
        cache_discovery=False,
    )

    assert client is mock_build.return_value


@pytest.fixture
def classroom_client():
    with patch(
        "grademate.gateways.classroom.create_classroom_client",
    ) as mock_create:
        yield mock_create.return_value


def test_list_instructor_courses(classroom_client):
    credentials = Mock()

    classroom_client.courses.return_value.list.return_value.execute.return_value = {
        "courses": [
            {
                "id": "course-123",
                "name": "GradeMate Test Course",
                "section": "Team 5",
            }
        ]
    }

    result = list_instructor_courses(credentials)

    assert result == [
        {
            "classroom_course_id": "course-123",
            "name": "GradeMate Test Course",
            "section": "Team 5",
        }
    ]

    classroom_client.courses.return_value.list.assert_called_once_with(
        teacherId="me",
        courseStates=["ACTIVE"],
        pageSize=100,
        pageToken=None,
    )


def test_list_empty_courses(classroom_client):
    classroom_client.courses.return_value.list.return_value.execute.return_value = {}

    result = list_instructor_courses(Mock())

    assert result == []


def test_course_without_section(classroom_client):
    classroom_client.courses.return_value.list.return_value.execute.return_value = {
        "courses": [
            {
                "id": "course-456",
                "name": "Programming 101",
            }
        ]
    }

    result = list_instructor_courses(Mock())

    assert result == [
        {
            "classroom_course_id": "course-456",
            "name": "Programming 101",
            "section": "",
        }
    ]


def test_list_courses_with_pagination(classroom_client):
    list_method = classroom_client.courses.return_value.list

    list_method.return_value.execute.side_effect = [
        {
            "courses": [
                {
                    "id": "course-1",
                    "name": "Programming",
                }
            ],
            "nextPageToken": "page-2",
        },
        {
            "courses": [
                {
                    "id": "course-2",
                    "name": "Data Structures",
                }
            ],
            "nextPageToken": "page-3",
        },
        {
            "courses": [
                {
                    "id": "course-3",
                    "name": "Algorithms",
                }
            ]
        },
    ]

    result = list_instructor_courses(Mock())

    assert len(result) == 3

    assert [course["classroom_course_id"] for course in result] == [
        "course-1",
        "course-2",
        "course-3",
    ]

    assert list_method.call_count == 3

    assert [call.kwargs["pageToken"] for call in list_method.call_args_list] == [
        None,
        "page-2",
        "page-3",
    ]


def test_empty_page_with_next_page_token(classroom_client):
    classroom_client.courses.return_value.list.return_value.execute.side_effect = [
        {
            "courses": [],
            "nextPageToken": "page-2",
        },
        {
            "courses": [
                {
                    "id": "course-1",
                    "name": "Programming",
                }
            ]
        },
    ]

    result = list_instructor_courses(Mock())

    assert len(result) == 1
    assert result[0]["classroom_course_id"] == "course-1"


def test_classroom_api_error_is_propagated(classroom_client):
    classroom_client.courses.return_value.list.return_value.execute.side_effect = RuntimeError(
        "Classroom API unavailable"
    )

    with pytest.raises(
        RuntimeError,
        match="Classroom API unavailable",
    ):
        list_instructor_courses(Mock())


def test_create_coursework(classroom_client):
    credentials = Mock()

    coursework = {
        "title": "Python Assignment",
        "description": "Write a Python program.",
        "workType": "ASSIGNMENT",
        "state": "PUBLISHED",
        "maxPoints": 100,
    }

    create_method = classroom_client.courses.return_value.courseWork.return_value.create

    create_method.return_value.execute.return_value = {
        "id": "assignment-123",
        "state": "PUBLISHED",
    }

    result = create_coursework(
        credentials,
        "course-123",
        coursework,
    )

    create_method.assert_called_once_with(
        courseId="course-123",
        body=coursework,
    )

    assert result["id"] == "assignment-123"
    assert result["state"] == "PUBLISHED"


def test_create_coursework_api_error(classroom_client):
    create_method = classroom_client.courses.return_value.courseWork.return_value.create

    create_method.return_value.execute.side_effect = RuntimeError("Classroom API unavailable")

    with pytest.raises(
        RuntimeError,
        match="Classroom API unavailable",
    ):
        create_coursework(
            Mock(),
            "course-123",
            {"title": "Python Assignment"},
        )


def test_list_turned_in_submissions():
    credentials = Mock()

    with patch("grademate.gateways.classroom.create_classroom_client") as mock_client:
        classroom = mock_client.return_value

        coursework = classroom.courses.return_value.courseWork.return_value
        student_submissions = coursework.studentSubmissions.return_value
        list_method = student_submissions.list

        expected = [
            {
                "id": "submission-1",
                "userId": "student-1",
                "state": "TURNED_IN",
            }
        ]

        list_method.return_value.execute.return_value = {"studentSubmissions": expected}

        result = list_turned_in_submissions(
            credentials,
            "course-1",
            "assignment-1",
        )

        assert result == expected

        mock_client.assert_called_once_with(credentials)

        list_method.assert_called_once_with(
            courseId="course-1",
            courseWorkId="assignment-1",
            states=["TURNED_IN"],
            pageSize=100,
            pageToken=None,
        )


def test_list_turned_in_submissions_pagination():
    credentials = Mock()

    with patch("grademate.gateways.classroom.create_classroom_client") as mock_client:
        classroom = mock_client.return_value

        coursework = classroom.courses.return_value.courseWork.return_value
        student_submissions = coursework.studentSubmissions.return_value
        list_method = student_submissions.list

        list_method.return_value.execute.side_effect = [
            {
                "studentSubmissions": [{"id": "submission-1", "state": "TURNED_IN"}],
                "nextPageToken": "page-2",
            },
            {"studentSubmissions": [{"id": "submission-2", "state": "TURNED_IN"}]},
        ]

        result = list_turned_in_submissions(
            credentials,
            "course-1",
            "assignment-1",
        )

        assert len(result) == 2
        assert result[0]["id"] == "submission-1"
        assert result[1]["id"] == "submission-2"

        assert list_method.call_count == 2
        assert list_method.call_args_list[0].kwargs["pageToken"] is None
        assert list_method.call_args_list[1].kwargs["pageToken"] == "page-2"


def test_list_turned_in_submissions_empty():
    credentials = Mock()

    with patch("grademate.gateways.classroom.create_classroom_client") as mock_client:
        classroom = mock_client.return_value

        coursework = classroom.courses.return_value.courseWork.return_value
        student_submissions = coursework.studentSubmissions.return_value
        list_method = student_submissions.list

        list_method.return_value.execute.return_value = {}

        result = list_turned_in_submissions(
            credentials,
            "course-1",
            "assignment-1",
        )

        assert result == []


def test_list_turned_in_submissions_api_error():
    credentials = Mock()

    with patch("grademate.gateways.classroom.create_classroom_client") as mock_client:
        classroom = mock_client.return_value

        coursework = classroom.courses.return_value.courseWork.return_value
        student_submissions = coursework.studentSubmissions.return_value
        list_method = student_submissions.list

        list_method.return_value.execute.side_effect = RuntimeError("Classroom API error")

        with pytest.raises(RuntimeError, match="Classroom API error"):
            list_turned_in_submissions(
                credentials,
                "course-1",
                "assignment-1",
            )


def test_get_student_profile(classroom_client):
    credentials = Mock()

    get_method = classroom_client.courses.return_value.students.return_value.get

    get_method.return_value.execute.return_value = {
        "profile": {
            "id": "student-123",
            "name": {
                "fullName": "Test Student",
            },
            "emailAddress": "student@example.com",
        }
    }

    result = get_student_profile(
        credentials,
        "course-123",
        "student-123",
    )

    assert result == {
        "google_id": "student-123",
        "display_name": "Test Student",
        "email": "student@example.com",
    }

    get_method.assert_called_once_with(
        courseId="course-123",
        userId="student-123",
    )


def test_get_student_profile_without_email(classroom_client):
    get_method = classroom_client.courses.return_value.students.return_value.get

    get_method.return_value.execute.return_value = {
        "profile": {
            "id": "student-456",
            "name": {
                "fullName": "Another Student",
            },
        }
    }

    result = get_student_profile(
        Mock(),
        "course-123",
        "student-456",
    )

    assert result == {
        "google_id": "student-456",
        "display_name": "Another Student",
        "email": "",
    }


def test_get_student_profile_api_error(classroom_client):
    get_method = classroom_client.courses.return_value.students.return_value.get

    get_method.return_value.execute.side_effect = RuntimeError("Classroom API unavailable")

    with pytest.raises(RuntimeError, match="Classroom API unavailable"):
        get_student_profile(
            Mock(),
            "course-123",
            "student-789",
        )
