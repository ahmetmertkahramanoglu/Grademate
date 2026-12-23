"""Tests for the Google Classroom gateway."""

from unittest.mock import Mock, patch

import pytest

from grademate.gateways.classroom import (
    create_classroom_client,
    create_coursework,
    get_coursework,
    get_student_profile,
    get_submission,
    list_instructor_courses,
    list_student_courses,
    list_turned_in_submissions,
    patch_grade,
    return_submission,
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


def test_list_student_courses(classroom_client):
    list_method = classroom_client.courses.return_value.list
    list_method.return_value.execute.return_value = {
        "courses": [{"id": "course-9", "name": "GradeMate Test Course"}]
    }

    assert list_student_courses(Mock()) == [
        {
            "classroom_course_id": "course-9",
            "name": "GradeMate Test Course",
            "section": "",
        }
    ]
    list_method.assert_called_once_with(
        studentId="me",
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


def test_get_submission(classroom_client):
    """Verify retrieval of a specific student submission."""
    credentials = Mock()

    resource = (
        classroom_client.courses.return_value
        .courseWork.return_value
        .studentSubmissions.return_value
    )

    expected = {
        "id": "submission-1",
        "state": "TURNED_IN",
    }

    resource.get.return_value.execute.return_value = expected

    result = get_submission(
        credentials,
        "course-1",
        "coursework-1",
        "submission-1",
    )

    resource.get.assert_called_once_with(
        courseId="course-1",
        courseWorkId="coursework-1",
        id="submission-1",
    )

    assert result == expected


def test_patch_grade(classroom_client):
    """Verify that both Classroom grade fields are updated."""
    credentials = Mock()

    resource = (
        classroom_client.courses.return_value
        .courseWork.return_value
        .studentSubmissions.return_value
    )

    expected = {
        "id": "submission-1",
        "draftGrade": 85.0,
        "assignedGrade": 85.0,
    }

    resource.patch.return_value.execute.return_value = expected

    result = patch_grade(
        credentials,
        "course-1",
        "coursework-1",
        "submission-1",
        85.0,
    )

    resource.patch.assert_called_once_with(
        courseId="course-1",
        courseWorkId="coursework-1",
        id="submission-1",
        updateMask="draftGrade,assignedGrade",
        body={
            "draftGrade": 85.0,
            "assignedGrade": 85.0,
        },
    )

    assert result == expected


def test_return_submission(classroom_client):
    """Verify that a graded submission is returned."""
    credentials = Mock()

    resource = (
        classroom_client.courses.return_value
        .courseWork.return_value
        .studentSubmissions.return_value
    )

    resource.return_.return_value.execute.return_value = {}

    result = return_submission(
        credentials,
        "course-1",
        "coursework-1",
        "submission-1",
    )

    resource.return_.assert_called_once_with(
        courseId="course-1",
        courseWorkId="coursework-1",
        id="submission-1",
        body={},
    )

    assert result == {}


def test_get_submission_api_error(classroom_client):
    """Verify that submission retrieval errors are propagated."""
    credentials = Mock()

    resource = (
        classroom_client.courses.return_value
        .courseWork.return_value
        .studentSubmissions.return_value
    )

    resource.get.return_value.execute.side_effect = RuntimeError(
        "Classroom API error"
    )

    with pytest.raises(RuntimeError, match="Classroom API error"):
        get_submission(
            credentials,
            "course-1",
            "coursework-1",
            "submission-1",
        )


def test_patch_grade_api_error(classroom_client):
    """Verify that grade writing errors are propagated."""
    credentials = Mock()

    resource = (
        classroom_client.courses.return_value
        .courseWork.return_value
        .studentSubmissions.return_value
    )

    resource.patch.return_value.execute.side_effect = RuntimeError(
        "Grade writing failed"
    )

    with pytest.raises(RuntimeError, match="Grade writing failed"):
        patch_grade(
            credentials,
            "course-1",
            "coursework-1",
            "submission-1",
            85.0,
        )


def test_return_submission_api_error(classroom_client):
    """Verify that submission return errors are propagated."""
    credentials = Mock()

    resource = (
        classroom_client.courses.return_value
        .courseWork.return_value
        .studentSubmissions.return_value
    )

    resource.return_.return_value.execute.side_effect = RuntimeError(
        "Submission return failed"
    )

    with pytest.raises(RuntimeError, match="Submission return failed"):
        return_submission(
            credentials,
            "course-1",
            "coursework-1",
            "submission-1",
        )

def test_get_coursework_success(classroom_client):
    """Retrieve coursework details from Google Classroom."""
    credentials = Mock()

    expected_coursework = {
        "id": "coursework-1",
        "courseId": "course-1",
        "title": "Factorial Assignment",
        "state": "PUBLISHED",
        "associatedWithDeveloper": True,
        "maxPoints": 100,
    }

    coursework_api = classroom_client.courses().courseWork()

    coursework_api.get.return_value.execute.return_value = (
        expected_coursework
    )

    result = get_coursework(
        credentials,
        "course-1",
        "coursework-1",
    )

    assert result == expected_coursework

    coursework_api.get.assert_called_once_with(
        courseId="course-1",
        id="coursework-1",
    )

    coursework_api.get.return_value.execute.assert_called_once_with()


def test_get_coursework_api_error(classroom_client):
    """Propagate coursework retrieval errors to the service."""
    credentials = Mock()

    coursework_api = classroom_client.courses().courseWork()

    coursework_api.get.return_value.execute.side_effect = (
        RuntimeError("Coursework retrieval failed")
    )

    with pytest.raises(
        RuntimeError,
        match="Coursework retrieval failed",
    ):
        get_coursework(
            credentials,
            "course-1",
            "coursework-1",
        )

    coursework_api.get.assert_called_once_with(
        courseId="course-1",
        id="coursework-1",
    )

    coursework_api.get.return_value.execute.assert_called_once_with()
