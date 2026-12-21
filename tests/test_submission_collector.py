"""Tests for collecting Google Classroom submissions."""

from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from sqlalchemy import select

from grademate.db import init_db, make_engine, make_session_factory
from grademate.models.domain import (
    Assignment,
    AssignmentStatus,
    Course,
    Role,
    Submission,
    SubmissionFile,
    SubmissionStatus,
    User,
)
from grademate.services.submission_collector import SubmissionCollector


@pytest.fixture
def session():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    factory = make_session_factory(engine)

    with factory() as session:
        yield session

    engine.dispose()


@pytest.fixture
def published_assignment(session):
    instructor = User(
        google_id="teacher-1",
        email="teacher@example.com",
        display_name="Test Teacher",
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
        max_points=100,
        classroom_coursework_id="assignment-1",
        status=AssignmentStatus.PUBLISHED,
    )

    session.add_all([instructor, course, assignment])
    session.commit()

    return assignment, instructor


@pytest.fixture
def classroom_submission():
    return {
        "id": "submission-1",
        "userId": "student-1",
        "state": "TURNED_IN",
        "late": False,
        "submissionHistory": [
            {
                "stateHistory": {
                    "state": "TURNED_IN",
                    "stateTimestamp": "2026-12-08T10:00:00Z",
                }
            }
        ],
        "assignmentSubmission": {
            "attachments": [
                {
                    "driveFile": {
                        "id": "drive-file-1",
                        "title": "factorial.py",
                    }
                }
            ]
        },
    }


@pytest.fixture
def google_mocks(classroom_submission):
    module = "grademate.services.submission_collector"

    with (
        patch(f"{module}.load_credentials") as credentials,
        patch(f"{module}.list_turned_in_submissions") as submissions,
        patch(f"{module}.get_student_profile") as profile,
        patch(f"{module}.download_file") as download,
    ):
        credentials.return_value = Mock(valid=True)

        submissions.return_value = [classroom_submission]

        profile.return_value = {
            "google_id": "student-1",
            "display_name": "Test Student",
            "email": "student@example.com",
        }

        download.return_value = b"print(120)"

        yield {
            "credentials": credentials,
            "submissions": submissions,
            "profile": profile,
            "download": download,
        }


def test_collect_submission(
    session,
    published_assignment,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment

    collector = SubmissionCollector(session, tmp_path)

    collected = collector.collect(
        assignment.id,
        instructor.id,
    )

    session.commit()

    assert len(collected) == 1

    submission = collected[0]

    assert submission.assignment_id == assignment.id
    assert submission.classroom_submission_id == "submission-1"
    assert submission.student.google_id == "student-1"
    assert submission.student.role is Role.STUDENT
    assert submission.status is SubmissionStatus.EVALUATING
    assert submission.version == 1
    assert submission.is_late is False
    assert len(submission.anon_id) == 32
    assert submission.turned_in_at.isoformat() == "2026-12-08T10:00:00"

    assert len(submission.files) == 1

    saved_file = submission.files[0]

    assert saved_file.file_name == "factorial.py"
    assert saved_file.drive_file_id == "drive-file-1"

    paths = list(tmp_path.glob("*.py"))

    assert len(paths) == 1
    assert paths[0].read_bytes() == b"print(120)"
    assert paths[0].name != "factorial.py"
    assert str(paths[0]) == saved_file.local_path

    google_mocks["download"].assert_called_once()


def test_collect_does_not_duplicate_submission(
    session,
    published_assignment,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment

    collector = SubmissionCollector(session, tmp_path)

    first = collector.collect(assignment.id, instructor.id)
    session.commit()

    second = collector.collect(assignment.id, instructor.id)
    session.commit()

    assert len(first) == 1
    assert second == []

    submissions = session.scalars(select(Submission)).all()
    files = session.scalars(select(SubmissionFile)).all()

    assert len(submissions) == 1
    assert len(files) == 1
    assert len(list(tmp_path.glob("*.py"))) == 1

    google_mocks["download"].assert_called_once()


def test_collect_without_python_file(
    session,
    published_assignment,
    classroom_submission,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment

    classroom_submission["assignmentSubmission"]["attachments"] = [
        {
            "driveFile": {
                "id": "document-1",
                "title": "report.pdf",
            }
        }
    ]

    collector = SubmissionCollector(session, tmp_path)

    collected = collector.collect(assignment.id, instructor.id)
    session.commit()

    assert len(collected) == 1
    assert collected[0].files == []
    assert collected[0].status is SubmissionStatus.EVALUATING

    google_mocks["download"].assert_not_called()


def test_collect_empty_submissions(
    session,
    published_assignment,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment

    google_mocks["submissions"].return_value = []

    collector = SubmissionCollector(session, tmp_path)

    collected = collector.collect(assignment.id, instructor.id)

    assert collected == []
    assert session.scalars(select(Submission)).all() == []

    google_mocks["download"].assert_not_called()


def test_collect_rejects_student(
    session,
    published_assignment,
    tmp_path,
):
    assignment, _ = published_assignment

    student = User(
        google_id="student-2",
        email="another@example.com",
        display_name="Another Student",
        role=Role.STUDENT,
    )

    session.add(student)
    session.commit()

    collector = SubmissionCollector(session, tmp_path)

    with pytest.raises(PermissionError):
        collector.collect(assignment.id, student.id)


def test_collect_rejects_unauthorized_instructor(
    session,
    published_assignment,
    tmp_path,
):
    assignment, _ = published_assignment

    instructor = User(
        google_id="teacher-2",
        email="another@example.com",
        display_name="Another Teacher",
        role=Role.INSTRUCTOR,
    )

    session.add(instructor)
    session.commit()

    collector = SubmissionCollector(session, tmp_path)

    with pytest.raises(ValueError, match="access denied"):
        collector.collect(assignment.id, instructor.id)


def test_collect_rejects_draft_assignment(
    session,
    published_assignment,
    tmp_path,
):
    assignment, instructor = published_assignment

    assignment.status = AssignmentStatus.DRAFT
    session.commit()

    collector = SubmissionCollector(session, tmp_path)

    with pytest.raises(ValueError, match="Only published"):
        collector.collect(assignment.id, instructor.id)


def test_collect_download_failure(
    session,
    published_assignment,
    classroom_submission,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment

    classroom_submission["assignmentSubmission"]["attachments"].append(
        {
            "driveFile": {
                "id": "drive-file-2",
                "title": "second.py",
            }
        }
    )

    google_mocks["download"].side_effect = [
        b"print(120)",
        RuntimeError("Download failed"),
    ]

    collector = SubmissionCollector(session, tmp_path)

    with pytest.raises(RuntimeError, match="Download failed"):
        collector.collect(assignment.id, instructor.id)

    assert session.scalars(select(Submission)).all() == []
    assert session.scalars(select(SubmissionFile)).all() == []
    assert list(tmp_path.glob("*.py")) == []


def test_collect_resubmission(
    session,
    published_assignment,
    classroom_submission,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment
    collector = SubmissionCollector(session, tmp_path)

    first = collector.collect(assignment.id, instructor.id)[0]
    first.status = SubmissionStatus.READY_FOR_REVIEW
    session.commit()

    classroom_submission["submissionHistory"].append(
        {
            "stateHistory": {
                "state": "TURNED_IN",
                "stateTimestamp": "2026-12-08T11:00:00Z",
            }
        }
    )

    google_mocks["download"].return_value = b"print(720)"

    collected = collector.collect(assignment.id, instructor.id)
    session.commit()

    assert len(collected) == 1

    second = collected[0]

    assert first.status is SubmissionStatus.SUPERSEDED
    assert first.version == 1

    assert second.version == 2
    assert second.status is SubmissionStatus.EVALUATING
    assert second.id != first.id
    assert second.student_id == first.student_id
    assert second.anon_id != first.anon_id
    assert second.classroom_submission_id == first.classroom_submission_id

    assert len(session.scalars(select(Submission)).all()) == 2
    assert len(list(tmp_path.glob("*.py"))) == 2

    assert len(first.files) == 1
    assert len(second.files) == 1

    first_path = Path(first.files[0].local_path)
    second_path = Path(second.files[0].local_path)

    assert first_path != second_path
    assert first_path.read_bytes() == b"print(120)"
    assert second_path.read_bytes() == b"print(720)"

    assert collector.collect(assignment.id, instructor.id) == []

    assert google_mocks["download"].call_count == 2


def test_collect_older_submission_is_ignored(
    session,
    published_assignment,
    classroom_submission,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment
    collector = SubmissionCollector(session, tmp_path)

    first = collector.collect(assignment.id, instructor.id)[0]
    session.commit()

    classroom_submission["submissionHistory"] = [
        {
            "stateHistory": {
                "state": "TURNED_IN",
                "stateTimestamp": "2026-12-08T09:00:00Z",
            }
        }
    ]

    collected = collector.collect(assignment.id, instructor.id)

    assert collected == []
    assert first.version == 1
    assert first.status is SubmissionStatus.EVALUATING
    assert len(session.scalars(select(Submission)).all()) == 1

    google_mocks["download"].assert_called_once()


def test_collect_resubmission_after_return(
    session,
    published_assignment,
    classroom_submission,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment
    collector = SubmissionCollector(session, tmp_path)

    first = collector.collect(assignment.id, instructor.id)[0]
    first.status = SubmissionStatus.RETURNED
    session.commit()

    classroom_submission["submissionHistory"].append(
        {
            "stateHistory": {
                "state": "TURNED_IN",
                "stateTimestamp": "2026-12-08T12:00:00Z",
            }
        }
    )

    collected = collector.collect(assignment.id, instructor.id)
    session.commit()

    assert len(collected) == 1
    assert first.status is SubmissionStatus.RETURNED
    assert first.version == 1

    second = collected[0]

    assert second.version == 2
    assert second.status is SubmissionStatus.EVALUATING

    assert len(session.scalars(select(Submission)).all()) == 2


def test_collect_missing_submission_timestamp(
    session,
    published_assignment,
    classroom_submission,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment
    collector = SubmissionCollector(session, tmp_path)

    first = collector.collect(assignment.id, instructor.id)[0]
    session.commit()

    classroom_submission["submissionHistory"] = []

    collected = collector.collect(assignment.id, instructor.id)

    assert collected == []
    assert first.version == 1
    assert first.status is SubmissionStatus.EVALUATING

    google_mocks["download"].assert_called_once()


def test_collect_resubmission_download_failure(
    session,
    published_assignment,
    classroom_submission,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment
    collector = SubmissionCollector(session, tmp_path)

    first = collector.collect(assignment.id, instructor.id)[0]
    first.status = SubmissionStatus.READY_FOR_REVIEW
    session.commit()

    classroom_submission["submissionHistory"].append(
        {
            "stateHistory": {
                "state": "TURNED_IN",
                "stateTimestamp": "2026-12-08T13:00:00Z",
            }
        }
    )

    google_mocks["download"].side_effect = RuntimeError("Download failed")

    with pytest.raises(RuntimeError, match="Download failed"):
        collector.collect(assignment.id, instructor.id)

    assert first.status is SubmissionStatus.READY_FOR_REVIEW
    assert first.version == 1

    assert len(session.scalars(select(Submission)).all()) == 1
    assert len(session.scalars(select(SubmissionFile)).all()) == 1
    assert len(list(tmp_path.glob("*.py"))) == 1


def test_download_filename_collision_preserves_existing_file(
    session,
    google_mocks,
    tmp_path,
):
    collector = SubmissionCollector(session, tmp_path)

    fixed_uuid = "a" * 32
    existing_file = tmp_path / f"{fixed_uuid}.py"
    original_content = b"print('Existing submission')"

    existing_file.write_bytes(original_content)

    with patch(
        "grademate.services.submission_collector.uuid4",
        return_value=Mock(hex=fixed_uuid),
    ):
        with pytest.raises(FileExistsError):
            collector._download_python_file(
                Mock(),
                "drive-file-1",
            )

    assert existing_file.exists()
    assert existing_file.read_bytes() == original_content
    assert len(list(tmp_path.glob("*.py"))) == 1

    google_mocks["download"].assert_called_once()


def test_collect_outer_transaction_rollback(
    session,
    published_assignment,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment

    collector = SubmissionCollector(session, tmp_path)

    collected = collector.collect(
        assignment.id,
        instructor.id,
    )

    assert len(collected) == 1
    assert len(list(tmp_path.glob("*.py"))) == 1

    session.rollback()

    assert session.scalars(select(Submission)).all() == []
    assert session.scalars(select(SubmissionFile)).all() == []
    assert list(tmp_path.glob("*.py")) == []


def test_collect_committed_file_survives_later_rollback(
    session,
    published_assignment,
    classroom_submission,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment
    collector = SubmissionCollector(session, tmp_path)

    collector.collect(assignment.id, instructor.id)
    session.commit()

    original_file = next(tmp_path.glob("*.py"))

    classroom_submission["submissionHistory"].append(
        {
            "stateHistory": {
                "state": "TURNED_IN",
                "stateTimestamp": "2026-12-08T14:00:00Z",
            }
        }
    )

    google_mocks["download"].return_value = b"print(720)"

    collector.collect(assignment.id, instructor.id)

    assert len(list(tmp_path.glob("*.py"))) == 2

    session.rollback()

    submissions = session.scalars(select(Submission)).all()

    assert len(submissions) == 1
    assert submissions[0].version == 1
    assert submissions[0].status is SubmissionStatus.EVALUATING

    assert list(tmp_path.glob("*.py")) == [original_file]
    assert original_file.read_bytes() == b"print(120)"


def test_collect_commit_failure(
    session,
    published_assignment,
    google_mocks,
    tmp_path,
):
    assignment, instructor = published_assignment
    collector = SubmissionCollector(session, tmp_path)

    collector.collect(assignment.id, instructor.id)

    assert len(list(tmp_path.glob("*.py"))) == 1

    connection = session.connection()

    with patch.object(
        connection.dialect,
        "do_commit",
        side_effect=RuntimeError("Commit failed"),
    ):
        with pytest.raises(RuntimeError, match="Commit failed"):
            session.commit()

    session.rollback()

    assert session.scalars(select(Submission)).all() == []
    assert session.scalars(select(SubmissionFile)).all() == []
    assert list(tmp_path.glob("*.py")) == []
