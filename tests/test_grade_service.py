"""Tests for instructor approval and grade return operations."""

import socket
import ssl
from datetime import datetime
from unittest.mock import Mock

import pytest
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError
from httplib2 import ServerNotFoundError
from sqlalchemy import select

from grademate.db import (
    init_db,
    make_engine,
    make_session_factory,
    session_scope,
)
from grademate.models.domain import (
    Approval,
    Assignment,
    AssignmentStatus,
    AuditEntry,
    Course,
    CriterionScore,
    Proposal,
    Role,
    RubricCriterion,
    Submission,
    SubmissionStatus,
    User,
)
from grademate.services.grade_service import GradeReturnError, GradeService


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
            classroom_coursework_id="coursework-1",
            title="Factorial",
            max_points=100,
            status=AssignmentStatus.PUBLISHED,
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
        )

        submission = Submission(
            assignment=assignment,
            student=student,
            classroom_submission_id="submission-1",
            anon_id="anon-1",
            version=1,
            status=SubmissionStatus.READY_FOR_REVIEW,
        )

        proposal = Proposal(
            total=80,
            feedback="AI feedback.",
            is_valid=True,
            scores=[
                CriterionScore(
                    criterion=assignment.criteria[0],
                    score=55,
                    justification="Mostly correct.",
                ),
                CriterionScore(
                    criterion=assignment.criteria[1],
                    score=25,
                    justification="Readable code.",
                ),
            ],
        )

        submission.proposals.append(proposal)

        session.add_all([
            instructor,
            student,
            other_instructor,
            course,
            assignment,
            submission,
        ])

        session.flush()

        return {
            "instructor_id": instructor.id,
            "student_id": student.id,
            "other_instructor_id": other_instructor.id,
            "course_id": course.id,
            "assignment_id": assignment.id,
            "submission_id": submission.id,
            "proposal_id": proposal.id,
            "correctness_id": assignment.criteria[0].id,
            "readability_id": assignment.criteria[1].id,
            "scores": {
                assignment.criteria[0].id: 65,
                assignment.criteria[1].id: 25,
            },
        }


def test_approve_submission(factory, sample_data):
    with session_scope(factory) as session:
        service = GradeService(session)

        approval = service.approve(
            submission_id=sample_data["submission_id"],
            scores=sample_data["scores"],
            feedback="Instructor feedback.",
            user_id=sample_data["instructor_id"],
        )

        assert approval.final_total == 90
        assert approval.final_feedback == "Instructor feedback."
        assert approval.approved_by_id == sample_data["instructor_id"]
        assert approval.approved_at is not None
        assert approval.returned_at is None

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.final_total == 90
        assert submission.approval.final_feedback == "Instructor feedback."


def test_approval_preserves_original_proposal(factory, sample_data):
    with session_scope(factory) as session:
        GradeService(session).approve(
            submission_id=sample_data["submission_id"],
            scores=sample_data["scores"],
            feedback="Updated feedback.",
            user_id=sample_data["instructor_id"],
        )

    with session_scope(factory) as session:
        proposal = session.get(
            Proposal,
            sample_data["proposal_id"],
        )

        assert proposal.total == 80
        assert proposal.feedback == "AI feedback."
        assert proposal.is_valid is True

        original_scores = {
            score.criterion_id: score.score
            for score in proposal.scores
        }

        assert original_scores == {
            sample_data["correctness_id"]: 55,
            sample_data["readability_id"]: 25,
        }


def test_approval_creates_audit_entry(factory, sample_data):
    with session_scope(factory) as session:
        GradeService(session).approve(
            submission_id=sample_data["submission_id"],
            scores=sample_data["scores"],
            feedback="Instructor feedback.",
            user_id=sample_data["instructor_id"],
        )

    with session_scope(factory) as session:
        audit = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == sample_data["submission_id"],
                AuditEntry.action == "approved",
            )
        ).one()

        assert audit.user_id == sample_data["instructor_id"]
        assert audit.created_at is not None

        assert audit.details["proposal_id"] == sample_data["proposal_id"]
        assert audit.details["submission_version"] == 1
        assert audit.details["previous_status"] == "ready_for_review"
        assert audit.details["ai_total"] == 80
        assert audit.details["final_total"] == 90
        assert audit.details["ai_feedback"] == "AI feedback."
        assert audit.details["final_feedback"] == "Instructor feedback."

        assert audit.details["ai_scores"] == {
            str(sample_data["correctness_id"]): 55,
            str(sample_data["readability_id"]): 25,
        }

        assert audit.details["final_scores"] == {
            str(sample_data["correctness_id"]): 65,
            str(sample_data["readability_id"]): 25,
        }


def test_student_cannot_approve(factory, sample_data):
    with session_scope(factory) as session:
        with pytest.raises(PermissionError, match="Only instructors"):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores=sample_data["scores"],
                feedback="Unauthorized feedback.",
                user_id=sample_data["student_id"],
            )

        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.READY_FOR_REVIEW
        assert submission.approval is None


def test_unauthorized_instructor_cannot_approve(factory, sample_data):
    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="access denied"):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores=sample_data["scores"],
                feedback="Unauthorized feedback.",
                user_id=sample_data["other_instructor_id"],
            )

        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        assert submission.approval is None


def test_outdated_submission_cannot_be_approved(factory, sample_data):
    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        newer_submission = Submission(
            assignment_id=submission.assignment_id,
            student_id=submission.student_id,
            classroom_submission_id=submission.classroom_submission_id,
            anon_id="anon-2",
            version=2,
            status=SubmissionStatus.EVALUATING,
        )

        session.add(newer_submission)
        session.flush()

        with pytest.raises(ValueError, match="newer submission version"):
            GradeService(session).approve(
                submission_id=submission.id,
                scores=sample_data["scores"],
                feedback="Outdated feedback.",
                user_id=sample_data["instructor_id"],
            )

        assert submission.approval is None


def test_submission_cannot_be_approved_twice(factory, sample_data):
    with session_scope(factory) as session:
        GradeService(session).approve(
            submission_id=sample_data["submission_id"],
            scores=sample_data["scores"],
            feedback="First approval.",
            user_id=sample_data["instructor_id"],
        )

    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="not ready for approval"):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores=sample_data["scores"],
                feedback="Second approval.",
                user_id=sample_data["instructor_id"],
            )

        approvals = session.scalars(
            select(Approval).where(
                Approval.submission_id == sample_data["submission_id"]
            )
        ).all()

        assert len(approvals) == 1
        assert approvals[0].final_feedback == "First approval."


def test_manual_review_can_be_approved(factory, sample_data):
    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        submission.status = SubmissionStatus.NEEDS_MANUAL_REVIEW
        submission.proposals.clear()

        approval = GradeService(session).approve(
            submission_id=submission.id,
            scores=sample_data["scores"],
            feedback="Manually evaluated.",
            user_id=sample_data["instructor_id"],
        )

        assert approval.final_total == 90
        assert submission.status is SubmissionStatus.APPROVED

    with session_scope(factory) as session:
        audit = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == sample_data["submission_id"],
                AuditEntry.action == "approved",
            )
        ).one()

        assert audit.details["proposal_id"] is None
        assert audit.details["ai_scores"] == {}
        assert audit.details["ai_total"] is None


def test_invalid_ai_proposal_cannot_be_approved(factory, sample_data):
    with session_scope(factory) as session:
        proposal = session.get(
            Proposal,
            sample_data["proposal_id"],
        )

        proposal.is_valid = False

        with pytest.raises(ValueError, match="valid AI proposal"):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores=sample_data["scores"],
                feedback="Invalid proposal.",
                user_id=sample_data["instructor_id"],
            )

        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        assert submission.approval is None


@pytest.mark.parametrize(
    "status",
    [
        SubmissionStatus.NOT_SUBMITTED,
        SubmissionStatus.EVALUATING,
        SubmissionStatus.APPROVED,
        SubmissionStatus.RETURNED,
        SubmissionStatus.SUPERSEDED,
    ],
)
def test_invalid_submission_status_cannot_be_approved(
    factory,
    sample_data,
    status,
):
    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        submission.status = status

        with pytest.raises(ValueError, match="not ready for approval"):
            GradeService(session).approve(
                submission_id=submission.id,
                scores=sample_data["scores"],
                feedback="Invalid status.",
                user_id=sample_data["instructor_id"],
            )

        assert submission.approval is None
        assert submission.status is status


@pytest.mark.parametrize(
    "invalid_score",
    [
        -1,
        71,
        float("nan"),
        float("inf"),
        float("-inf"),
        "65",
        None,
        True,
        False,
    ],
)
def test_invalid_criterion_score_rejected(
    factory,
    sample_data,
    invalid_score,
):
    scores = sample_data["scores"].copy()
    scores[sample_data["correctness_id"]] = invalid_score

    with session_scope(factory) as session:
        with pytest.raises(ValueError):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores=scores,
                feedback="Invalid score.",
                user_id=sample_data["instructor_id"],
            )

        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        assert submission.approval is None
        assert submission.status is SubmissionStatus.READY_FOR_REVIEW

        audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "approved",
            )
        ).all()

        assert audits == []


def test_missing_criterion_score_rejected(factory, sample_data):
    scores = {
        sample_data["correctness_id"]: 65,
    }

    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="every rubric criterion"):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores=scores,
                feedback="Missing criterion.",
                user_id=sample_data["instructor_id"],
            )


def test_extra_criterion_score_rejected(factory, sample_data):
    scores = sample_data["scores"].copy()
    scores[9999] = 10

    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="every rubric criterion"):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores=scores,
                feedback="Extra criterion.",
                user_id=sample_data["instructor_id"],
            )


def test_empty_scores_rejected(factory, sample_data):
    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="every rubric criterion"):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores={},
                feedback="Empty scores.",
                user_id=sample_data["instructor_id"],
            )


def test_invalid_rubric_rejected(factory, sample_data):
    with session_scope(factory) as session:
        assignment = session.get(
            Assignment,
            sample_data["assignment_id"],
        )

        assignment.max_points = 120

        with pytest.raises(ValueError, match="rubric is invalid"):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores=sample_data["scores"],
                feedback="Invalid rubric.",
                user_id=sample_data["instructor_id"],
            )


@pytest.mark.parametrize(
    "correctness, readability, expected_total",
    [
        (0, 0, 0),
        (70, 30, 100),
        (65.5, 24.5, 90),
        (0, 30, 30),
        (70, 0, 70),
    ],
)
def test_valid_score_boundaries(
    factory,
    sample_data,
    correctness,
    readability,
    expected_total,
):
    scores = {
        sample_data["correctness_id"]: correctness,
        sample_data["readability_id"]: readability,
    }

    with session_scope(factory) as session:
        approval = GradeService(session).approve(
            submission_id=sample_data["submission_id"],
            scores=scores,
            feedback="Valid scores.",
            user_id=sample_data["instructor_id"],
        )

        assert approval.final_total == pytest.approx(expected_total)


@pytest.mark.parametrize("feedback", [None, 123, True, []])
def test_invalid_feedback_rejected(factory, sample_data, feedback):
    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="Feedback must be a string"):
            GradeService(session).approve(
                submission_id=sample_data["submission_id"],
                scores=sample_data["scores"],
                feedback=feedback,
                user_id=sample_data["instructor_id"],
            )

        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        assert submission.approval is None
        assert submission.status is SubmissionStatus.READY_FOR_REVIEW


@pytest.fixture
def second_submission_id(factory, sample_data):
    with session_scope(factory) as session:
        assignment = session.get(
            Assignment,
            sample_data["assignment_id"],
        )

        student = User(
            google_id="student-2",
            email="student2@example.com",
            display_name="Second Student",
            role=Role.STUDENT,
        )

        submission = Submission(
            assignment=assignment,
            student=student,
            classroom_submission_id="submission-2",
            anon_id="anon-2",
            version=1,
            status=SubmissionStatus.READY_FOR_REVIEW,
        )

        session.add_all([student, submission])
        submission.proposals.append(
            Proposal(
                total=95,
                feedback="Second AI feedback.",
                is_valid=True,
                scores=[
                    CriterionScore(
                        criterion=assignment.criteria[0],
                        score=65,
                        justification="Correct solution.",
                    ),
                    CriterionScore(
                        criterion=assignment.criteria[1],
                        score=30,
                        justification="Readable code.",
                    ),
                ],
            )
        )

        session.flush()

        return submission.id


def test_approve_batch_success(
    factory,
    sample_data,
    second_submission_id,
):
    submission_ids = [
        sample_data["submission_id"],
        second_submission_id,
    ]

    with session_scope(factory) as session:
        approvals = GradeService(session).approve_batch(
            submission_ids=submission_ids,
            user_id=sample_data["instructor_id"],
        )

        assert len(approvals) == 2
        assert approvals[0].final_total == 80
        assert approvals[1].final_total == 95
        assert approvals[0].final_feedback == "AI feedback."
        assert approvals[1].final_feedback == "Second AI feedback."

    with session_scope(factory) as session:
        for submission_id in submission_ids:
            submission = session.get(Submission, submission_id)

            assert submission.status is SubmissionStatus.APPROVED
            assert submission.approval is not None
            assert submission.approval.returned_at is None

        audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id.in_(submission_ids),
                AuditEntry.action == "approved",
            )
        ).all()

        assert len(audits) == 2


def test_batch_uses_original_ai_scores(factory, sample_data):
    with session_scope(factory) as session:
        approvals = GradeService(session).approve_batch(
            submission_ids=[sample_data["submission_id"]],
            user_id=sample_data["instructor_id"],
        )

        assert approvals[0].final_total == 80

        audit = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == sample_data["submission_id"],
                AuditEntry.action == "approved",
            )
        ).one()

        assert audit.details["ai_scores"] == audit.details["final_scores"]
        assert audit.details["ai_total"] == audit.details["final_total"]
        assert audit.details["ai_feedback"] == audit.details["final_feedback"]


def test_empty_batch_rejected(factory, sample_data):
    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="No submissions selected"):
            GradeService(session).approve_batch(
                submission_ids=[],
                user_id=sample_data["instructor_id"],
            )


def test_duplicate_submission_ids_rejected(factory, sample_data):
    submission_id = sample_data["submission_id"]

    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="Duplicate submission IDs"):
            GradeService(session).approve_batch(
                submission_ids=[submission_id, submission_id],
                user_id=sample_data["instructor_id"],
            )

        submission = session.get(Submission, submission_id)

        assert submission.approval is None


@pytest.mark.parametrize(
    "status",
    [
        SubmissionStatus.NOT_SUBMITTED,
        SubmissionStatus.EVALUATING,
        SubmissionStatus.NEEDS_MANUAL_REVIEW,
        SubmissionStatus.APPROVED,
        SubmissionStatus.RETURNED,
        SubmissionStatus.SUPERSEDED,
    ],
)
def test_batch_rejects_ineligible_status(
    factory,
    sample_data,
    status,
):
    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        submission.status = status

        with pytest.raises(ValueError, match="not eligible"):
            GradeService(session).approve_batch(
                submission_ids=[submission.id],
                user_id=sample_data["instructor_id"],
            )

        assert submission.approval is None
        assert submission.status is status


def test_student_cannot_approve_batch(factory, sample_data):
    with session_scope(factory) as session:
        with pytest.raises(PermissionError, match="Only instructors"):
            GradeService(session).approve_batch(
                submission_ids=[sample_data["submission_id"]],
                user_id=sample_data["student_id"],
            )


def test_unauthorized_instructor_cannot_approve_batch(
    factory,
    sample_data,
):
    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="access denied"):
            GradeService(session).approve_batch(
                submission_ids=[sample_data["submission_id"]],
                user_id=sample_data["other_instructor_id"],
            )


def test_batch_rejects_invalid_proposal(factory, sample_data):
    with session_scope(factory) as session:
        proposal = session.get(
            Proposal,
            sample_data["proposal_id"],
        )

        proposal.is_valid = False

        with pytest.raises(ValueError, match="no valid AI proposal"):
            GradeService(session).approve_batch(
                submission_ids=[sample_data["submission_id"]],
                user_id=sample_data["instructor_id"],
            )


def test_batch_rejects_duplicate_criterion_scores(
    factory,
    sample_data,
):
    with session_scope(factory) as session:
        proposal = session.get(
            Proposal,
            sample_data["proposal_id"],
        )

        proposal.scores.append(
            CriterionScore(
                criterion_id=sample_data["correctness_id"],
                score=55,
                justification="Duplicate score.",
            )
        )

        with pytest.raises(ValueError, match="duplicate criterion scores"):
            GradeService(session).approve_batch(
                submission_ids=[sample_data["submission_id"]],
                user_id=sample_data["instructor_id"],
            )


def test_batch_rolls_back_if_second_submission_is_ineligible(
    factory,
    sample_data,
    second_submission_id,
):
    first_submission_id = sample_data["submission_id"]

    with session_scope(factory) as session:
        second_submission = session.get(
            Submission,
            second_submission_id,
        )

        second_submission.status = SubmissionStatus.NEEDS_MANUAL_REVIEW

    with session_scope(factory) as session:
        with pytest.raises(ValueError, match="not eligible"):
            GradeService(session).approve_batch(
                submission_ids=[
                    first_submission_id,
                    second_submission_id,
                ],
                user_id=sample_data["instructor_id"],
            )

    with session_scope(factory) as session:
        first_submission = session.get(
            Submission,
            first_submission_id,
        )

        second_submission = session.get(
            Submission,
            second_submission_id,
        )

        assert first_submission.status is SubmissionStatus.READY_FOR_REVIEW
        assert second_submission.status is SubmissionStatus.NEEDS_MANUAL_REVIEW

        assert first_submission.approval is None
        assert second_submission.approval is None

        assert session.scalars(select(Approval)).all() == []
        assert session.scalars(select(AuditEntry)).all() == []


def test_batch_respects_outer_transaction_rollback(
    factory,
    sample_data,
    second_submission_id,
):
    with pytest.raises(RuntimeError, match="Cancel transaction"):
        with session_scope(factory) as session:
            GradeService(session).approve_batch(
                submission_ids=[
                    sample_data["submission_id"],
                    second_submission_id,
                ],
                user_id=sample_data["instructor_id"],
            )

            raise RuntimeError("Cancel transaction")

    with session_scope(factory) as session:
        for submission_id in [
            sample_data["submission_id"],
            second_submission_id,
        ]:
            submission = session.get(Submission, submission_id)

            assert submission.status is SubmissionStatus.READY_FOR_REVIEW
            assert submission.approval is None

        assert session.scalars(select(Approval)).all() == []
        assert session.scalars(select(AuditEntry)).all() == []


@pytest.fixture
def approved_data(factory, sample_data):
    """Create a committed instructor-approved submission."""
    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        submission.turned_in_at = datetime(
            2026, 12, 8, 14, 0, 0
        )

        approval = GradeService(session).approve(
            submission_id=sample_data["submission_id"],
            scores=sample_data["scores"],
            feedback="Instructor feedback.",
            user_id=sample_data["instructor_id"],
        )

        approval_id = approval.id

    return {
        **sample_data,
        "approval_id": approval_id,
        "final_total": 90,
        "turned_in_at": "2026-12-08T14:00:00Z",
    }


@pytest.fixture
def mock_classroom(monkeypatch):
    """Mock Classroom operations without making real API requests."""
    credentials = Mock()

    coursework = {
        "id": "coursework-1",
        "courseId": "course-1",
        "associatedWithDeveloper": True,
        "state": "PUBLISHED",
        "maxPoints": 100,
    }

    remote_submission = {
        "id": "submission-1",
        "courseId": "course-1",
        "courseWorkId": "coursework-1",
        "userId": "student-1",
        "state": "TURNED_IN",
        "submissionHistory": [
            {
                "stateHistory": {
                    "state": "TURNED_IN",
                    "stateTimestamp": "2026-12-08T14:00:00Z",
                }
            }
        ],
    }

    mock_credentials = Mock(return_value=credentials)
    mock_get_coursework = Mock(return_value=coursework)
    mock_get_submission = Mock(return_value=remote_submission)
    mock_patch_grade = Mock()
    mock_return_submission = Mock()

    monkeypatch.setattr(
        GradeService,
        "_get_credentials",
        mock_credentials,
    )

    monkeypatch.setattr(
        "grademate.services.grade_service.get_coursework",
        mock_get_coursework,
    )

    monkeypatch.setattr(
        "grademate.services.grade_service.get_submission",
        mock_get_submission,
    )

    monkeypatch.setattr(
        "grademate.services.grade_service.patch_grade",
        mock_patch_grade,
    )

    monkeypatch.setattr(
        "grademate.services.grade_service.return_submission",
        mock_return_submission,
    )

    return {
        "credentials": credentials,
        "coursework": coursework,
        "remote_submission": remote_submission,
        "get_credentials": mock_credentials,
        "get_coursework": mock_get_coursework,
        "get_submission": mock_get_submission,
        "patch_grade": mock_patch_grade,
        "return_submission": mock_return_submission,
    }


def test_return_grade_success(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    returned_submission = {
        **graded_submission,
        "state": "RETURNED",
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        graded_submission,
        returned_submission,
    ]

    with session_scope(factory) as session:
        approval = GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

        assert approval.id == approved_data["approval_id"]
        assert approval.final_total == 90
        assert approval.returned_at is not None

        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.RETURNED

    credentials = mock_classroom["credentials"]

    mock_classroom["get_coursework"].assert_called_once_with(
        credentials,
        "course-1",
        "coursework-1",
    )

    mock_classroom["patch_grade"].assert_called_once_with(
        credentials,
        "course-1",
        "coursework-1",
        "submission-1",
        90,
    )

    mock_classroom["return_submission"].assert_called_once_with(
        credentials,
        "course-1",
        "coursework-1",
        "submission-1",
    )

    assert mock_classroom["get_submission"].call_count == 3


def test_return_grade_creates_audit_entry(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        graded_submission,
        {
            **graded_submission,
            "state": "RETURNED",
        },
    ]

    with session_scope(factory) as session:
        GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

    with session_scope(factory) as session:
        audit = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id
                == approved_data["submission_id"],
                AuditEntry.action == "returned",
            )
        ).one()

        assert audit.user_id == approved_data["instructor_id"]
        assert audit.created_at is not None

        assert audit.details == {
            "submission_version": 1,
            "approval_id": approved_data["approval_id"],
            "final_total": 90,
            "classroom_coursework_id": "coursework-1",
            "classroom_submission_id": "submission-1",
            "already_returned": False,
        }

        approval_audit = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id
                == approved_data["submission_id"],
                AuditEntry.action == "approved",
            )
        ).one()

        assert approval_audit.details["ai_total"] == 80
        assert approval_audit.details["final_total"] == 90


def test_returned_grade_is_persisted(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        graded_submission,
        {
            **graded_submission,
            "state": "RETURNED",
        },
    ]

    with session_scope(factory) as session:
        GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.RETURNED

        approval = submission.approval

        assert approval.id == approved_data["approval_id"]
        assert approval.final_total == 90
        assert approval.final_feedback == "Instructor feedback."
        assert approval.approved_by_id == approved_data["instructor_id"]
        assert approval.approved_at is not None
        assert approval.returned_at is not None

        approvals = session.scalars(
            select(Approval).where(
                Approval.submission_id == submission.id
            )
        ).all()

        assert len(approvals) == 1


def test_student_cannot_return_grade(
    factory,
    approved_data,
    mock_classroom,
):
    with pytest.raises(PermissionError, match="Only instructors"):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["student_id"],
            )

    mock_classroom["get_credentials"].assert_not_called()
    mock_classroom["get_coursework"].assert_not_called()
    mock_classroom["get_submission"].assert_not_called()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()


def test_unauthorized_instructor_cannot_return_grade(
    factory,
    approved_data,
    mock_classroom,
):
    with pytest.raises(ValueError, match="access denied"):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["other_instructor_id"],
            )

    mock_classroom["get_credentials"].assert_not_called()
    mock_classroom["get_coursework"].assert_not_called()
    mock_classroom["get_submission"].assert_not_called()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()


def test_unapproved_submission_cannot_be_returned(
    factory,
    sample_data,
    mock_classroom,
):
    with pytest.raises(ValueError, match="approval is required"):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=sample_data["submission_id"],
                user_id=sample_data["instructor_id"],
            )

    mock_classroom["get_credentials"].assert_not_called()
    mock_classroom["get_coursework"].assert_not_called()
    mock_classroom["get_submission"].assert_not_called()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.READY_FOR_REVIEW
        assert submission.approval is None


def test_uncommitted_approval_cannot_be_returned(
    factory,
    sample_data,
    mock_classroom,
):
    with pytest.raises(ValueError, match="fresh session"):
        with session_scope(factory) as session:
            service = GradeService(session)

            service.approve(
                submission_id=sample_data["submission_id"],
                scores=sample_data["scores"],
                feedback="Uncommitted approval.",
                user_id=sample_data["instructor_id"],
            )

            service.return_grade(
                submission_id=sample_data["submission_id"],
                user_id=sample_data["instructor_id"],
            )

    mock_classroom["get_credentials"].assert_not_called()
    mock_classroom["get_coursework"].assert_not_called()
    mock_classroom["get_submission"].assert_not_called()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            sample_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.READY_FOR_REVIEW
        assert submission.approval is None

        assert session.scalars(select(Approval)).all() == []
        assert session.scalars(select(AuditEntry)).all() == []


def test_outdated_submission_cannot_be_returned(
    factory,
    approved_data,
    mock_classroom,
):
    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        newer_submission = Submission(
            assignment_id=submission.assignment_id,
            student_id=submission.student_id,
            classroom_submission_id=submission.classroom_submission_id,
            anon_id="anon-new-version",
            version=2,
            status=SubmissionStatus.EVALUATING,
        )

        session.add(newer_submission)

    with pytest.raises(ValueError, match="newer submission version"):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    mock_classroom["get_credentials"].assert_not_called()
    mock_classroom["get_coursework"].assert_not_called()
    mock_classroom["get_submission"].assert_not_called()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()


@pytest.mark.parametrize(
    "status",
    [
        SubmissionStatus.NOT_SUBMITTED,
        SubmissionStatus.EVALUATING,
        SubmissionStatus.READY_FOR_REVIEW,
        SubmissionStatus.NEEDS_MANUAL_REVIEW,
        SubmissionStatus.SUPERSEDED,
    ],
)
def test_invalid_status_cannot_be_returned(
    factory,
    approved_data,
    mock_classroom,
    status,
):
    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        submission.status = status

    with pytest.raises(ValueError, match="Only approved submissions"):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    mock_classroom["get_credentials"].assert_not_called()
    mock_classroom["get_coursework"].assert_not_called()
    mock_classroom["get_submission"].assert_not_called()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is status
        assert submission.approval.returned_at is None


@pytest.mark.parametrize(
    "field, invalid_value, expected_error",
    [
        ("id", "wrong-coursework", "coursework ID mismatch"),
        ("courseId", "wrong-course", "course ID mismatch"),
        (
            "associatedWithDeveloper",
            False,
            "Only GradeMate-created coursework",
        ),
        (
            "associatedWithDeveloper",
            None,
            "Only GradeMate-created coursework",
        ),
        ("state", "DRAFT", "coursework is not published"),
        ("state", "DELETED", "coursework is not published"),
        ("maxPoints", 120, "maximum points do not match"),
    ],
)
def test_invalid_remote_coursework_rejected(
    factory,
    approved_data,
    mock_classroom,
    field,
    invalid_value,
    expected_error,
):
    mock_classroom["coursework"][field] = invalid_value

    with pytest.raises(ValueError, match=expected_error):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    mock_classroom["get_coursework"].assert_called_once()
    mock_classroom["get_submission"].assert_not_called()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.returned_at is None


@pytest.mark.parametrize(
    "field, invalid_value, expected_error",
    [
        ("id", "wrong-submission", "submission ID mismatch"),
        ("courseId", "wrong-course", "course ID mismatch"),
        (
            "courseWorkId",
            "wrong-coursework",
            "coursework ID mismatch",
        ),
        ("userId", "wrong-student", "student ID mismatch"),
    ],
)
def test_invalid_remote_submission_identity_rejected(
    factory,
    approved_data,
    mock_classroom,
    field,
    invalid_value,
    expected_error,
):
    mock_classroom["remote_submission"][field] = invalid_value

    with pytest.raises(ValueError, match=expected_error):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    mock_classroom["get_coursework"].assert_called_once()
    mock_classroom["get_submission"].assert_called_once()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.returned_at is None


@pytest.mark.parametrize(
    "remote_timestamp",
    [
        "2026-12-08T15:00:00Z",
        "2026-12-08T13:00:00Z",
    ],
)
def test_remote_submission_version_mismatch_rejected(
    factory,
    approved_data,
    mock_classroom,
    remote_timestamp,
):
    mock_classroom["remote_submission"]["submissionHistory"] = [
        {
            "stateHistory": {
                "state": "TURNED_IN",
                "stateTimestamp": remote_timestamp,
            }
        }
    ]

    with pytest.raises(ValueError, match="submission version has changed"):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.returned_at is None


def test_missing_remote_submission_history_rejected(
    factory,
    approved_data,
    mock_classroom,
):
    mock_classroom["remote_submission"]["submissionHistory"] = []

    with pytest.raises(ValueError, match="version could not be verified"):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()


def test_missing_local_submission_timestamp_rejected(
    factory,
    approved_data,
    mock_classroom,
):
    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        submission.turned_in_at = None

    with pytest.raises(ValueError, match="version could not be verified"):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()


@pytest.mark.parametrize(
    "remote_state",
    [
        "NEW",
        "CREATED",
        "RECLAIMED_BY_STUDENT",
        "SUBMISSION_STATE_UNSPECIFIED",
        None,
    ],
)
def test_ineligible_remote_submission_state_rejected(
    factory,
    approved_data,
    mock_classroom,
    remote_state,
):
    mock_classroom["remote_submission"]["state"] = remote_state

    with pytest.raises(ValueError, match="not eligible for grade return"):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.returned_at is None

        returned_audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).all()

        assert returned_audits == []


@pytest.mark.parametrize(
    "status, retryable, expected_message",
    [
        (400, False, "rejected the grade return operation"),
        (401, False, "Google session expired"),
        (403, False, "Permission denied"),
        (404, False, "was not found"),
        (429, True, "rate limit exceeded"),
        (500, True, "temporarily unavailable"),
        (502, True, "temporarily unavailable"),
        (503, True, "temporarily unavailable"),
    ],
)
def test_return_grade_http_error(
    factory,
    approved_data,
    mock_classroom,
    status,
    retryable,
    expected_message,
):
    response = Mock()
    response.status = status
    response.reason = "Test API error"

    mock_classroom["patch_grade"].side_effect = HttpError(
        response,
        b'{"error": {"message": "Internal API details"}}',
    )

    with pytest.raises(
        GradeReturnError,
        match=expected_message,
    ) as error:
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    assert error.value.retryable is retryable
    assert "Internal API details" not in str(error.value)

    mock_classroom["patch_grade"].assert_called_once()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.id == approved_data["approval_id"]
        assert submission.approval.final_total == 90
        assert submission.approval.returned_at is None

        returned_audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).all()

        assert returned_audits == []


def test_return_grade_refresh_error(
    factory,
    approved_data,
    mock_classroom,
):
    mock_classroom["get_credentials"].side_effect = RefreshError(
        "Internal credential error"
    )

    with pytest.raises(
        GradeReturnError,
        match="Google session could not be refreshed",
    ) as error:
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    assert error.value.retryable is False
    assert "Internal credential error" not in str(error.value)

    mock_classroom["get_coursework"].assert_not_called()
    mock_classroom["get_submission"].assert_not_called()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.final_total == 90
        assert submission.approval.returned_at is None


@pytest.mark.parametrize(
    "exception_type",
    [
        TransportError,
        ConnectionError,
        TimeoutError,
        socket.gaierror,
        ssl.SSLError,
        ServerNotFoundError,
    ],
)

def test_return_grade_connection_error(
    factory,
    approved_data,
    mock_classroom,
    exception_type,
):
    mock_classroom["patch_grade"].side_effect = exception_type(
        "Internal connection details"
    )

    with pytest.raises(
        GradeReturnError,
        match="Classroom operation could not be confirmed",
    ) as error:
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    assert error.value.retryable is True
    assert "Internal connection details" not in str(error.value)

    mock_classroom["patch_grade"].assert_called_once()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.id == approved_data["approval_id"]
        assert submission.approval.final_total == 90
        assert submission.approval.returned_at is None

        returned_audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).all()

        assert returned_audits == []


def test_return_submission_api_failure_preserves_approval(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        graded_submission,
    ]

    response = Mock()
    response.status = 503
    response.reason = "Service Unavailable"

    mock_classroom["return_submission"].side_effect = HttpError(
        response,
        b'{"error": {"message": "Service unavailable"}}',
    )

    with pytest.raises(
        GradeReturnError,
        match="temporarily unavailable",
    ) as error:
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    assert error.value.retryable is True

    mock_classroom["patch_grade"].assert_called_once()
    mock_classroom["return_submission"].assert_called_once()

    assert mock_classroom["get_submission"].call_count == 2

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.id == approved_data["approval_id"]
        assert submission.approval.final_total == 90
        assert submission.approval.final_feedback == "Instructor feedback."
        assert submission.approval.returned_at is None

        audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id
            )
        ).all()

        assert len(audits) == 1
        assert audits[0].action == "approved"


def test_retry_after_patch_grade_failure(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    returned_submission = {
        **graded_submission,
        "state": "RETURNED",
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        remote,
        graded_submission,
        returned_submission,
    ]

    mock_classroom["patch_grade"].side_effect = [
        TimeoutError("First attempt failed"),
        graded_submission,
    ]

    with pytest.raises(GradeReturnError) as error:
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    assert error.value.retryable is True
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.returned_at is None

    with session_scope(factory) as session:
        approval = GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

        assert approval.id == approved_data["approval_id"]
        assert approval.returned_at is not None

    assert mock_classroom["patch_grade"].call_count == 2
    mock_classroom["return_submission"].assert_called_once()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.RETURNED


def test_retry_after_return_failure_skips_grade_patch(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    returned_submission = {
        **graded_submission,
        "state": "RETURNED",
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        graded_submission,
        graded_submission,
        graded_submission,
        returned_submission,
    ]

    mock_classroom["return_submission"].side_effect = [
        TimeoutError("Return failed"),
        {},
    ]

    with pytest.raises(GradeReturnError) as error:
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    assert error.value.retryable is True

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED

    with session_scope(factory) as session:
        approval = GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

        assert approval.returned_at is not None

    mock_classroom["patch_grade"].assert_called_once()
    assert mock_classroom["return_submission"].call_count == 2

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.RETURNED


def test_retry_after_lost_return_response(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    returned_submission = {
        **graded_submission,
        "state": "RETURNED",
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        graded_submission,
        returned_submission,
    ]

    mock_classroom["return_submission"].side_effect = TimeoutError(
        "Return response was lost"
    )

    with pytest.raises(GradeReturnError) as error:
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    assert error.value.retryable is True

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.returned_at is None

    with session_scope(factory) as session:
        approval = GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

        assert approval.returned_at is not None

    mock_classroom["patch_grade"].assert_called_once()
    mock_classroom["return_submission"].assert_called_once()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.RETURNED

        audit = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).one()

        assert audit.details["already_returned"] is True


def test_already_returned_submission_is_idempotent(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        graded_submission,
        {
            **graded_submission,
            "state": "RETURNED",
        },
    ]

    with session_scope(factory) as session:
        approval = GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

        assert approval.returned_at is not None

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        original_returned_at = submission.approval.returned_at

    for name in (
        "get_credentials",
        "get_coursework",
        "get_submission",
        "patch_grade",
        "return_submission",
    ):
        mock_classroom[name].reset_mock()

    with session_scope(factory) as session:
        approval = GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

        assert approval.id == approved_data["approval_id"]
        assert approval.returned_at == original_returned_at

    mock_classroom["get_credentials"].assert_not_called()
    mock_classroom["get_coursework"].assert_not_called()
    mock_classroom["get_submission"].assert_not_called()
    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id
                == approved_data["submission_id"],
                AuditEntry.action == "returned",
            )
        ).all()

        assert len(audits) == 1

def test_different_remote_returned_grade_is_not_overwritten(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    remote["state"] = "RETURNED"
    remote["draftGrade"] = 85
    remote["assignedGrade"] = 85

    with pytest.raises(
        ValueError,
        match="different returned grade",
    ):
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    mock_classroom["patch_grade"].assert_not_called()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.final_total == 90
        assert submission.approval.returned_at is None

        returned_audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).all()

        assert returned_audits == []


def test_retry_after_local_rollback_reconciles_returned_grade(
    factory,
    approved_data,
    mock_classroom,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    returned_submission = {
        **graded_submission,
        "state": "RETURNED",
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        graded_submission,
        returned_submission,
        returned_submission,
    ]

    with pytest.raises(RuntimeError, match="Cancel transaction"):
        with session_scope(factory) as session:
            approval = GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

            assert approval.returned_at is not None

            raise RuntimeError("Cancel transaction")

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.returned_at is None

        returned_audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).all()

        assert returned_audits == []

    with session_scope(factory) as session:
        approval = GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

        assert approval.returned_at is not None

    mock_classroom["patch_grade"].assert_called_once()
    mock_classroom["return_submission"].assert_called_once()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.RETURNED

        audit = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).one()

        assert audit.details["already_returned"] is True


@pytest.mark.parametrize(
    "failure_stage, retryable, expected_message",
    [
        (
            "grade_verification",
            True,
            "Classroom grade could not be verified",
        ),
        (
            "return_verification",
            True,
            "Classroom submission return could not be verified",
        ),
        (
            "returned_grade_mismatch",
            False,
            "Returned Classroom grade does not match",
        ),
    ],
)
def test_return_grade_verification_failure(
    factory,
    approved_data,
    mock_classroom,
    failure_stage,
    retryable,
    expected_message,
):
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    returned_submission = {
        **graded_submission,
        "state": "RETURNED",
    }

    if failure_stage == "grade_verification":
        mock_classroom["get_submission"].side_effect = [
            remote,
            {
                **graded_submission,
                "draftGrade": 85,
                "assignedGrade": 85,
            },
        ]

    elif failure_stage == "return_verification":
        mock_classroom["get_submission"].side_effect = [
            remote,
            graded_submission,
            graded_submission,
        ]

    else:
        mock_classroom["get_submission"].side_effect = [
            remote,
            graded_submission,
            {
                **returned_submission,
                "assignedGrade": 85,
            },
        ]

    with pytest.raises(
        GradeReturnError,
        match=expected_message,
    ) as error:
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    assert error.value.retryable is retryable

    mock_classroom["patch_grade"].assert_called_once()

    if failure_stage == "grade_verification":
        mock_classroom["return_submission"].assert_not_called()
    else:
        mock_classroom["return_submission"].assert_called_once()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.id == approved_data["approval_id"]
        assert submission.approval.final_total == 90
        assert submission.approval.returned_at is None

        returned_audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).all()

        assert returned_audits == []


def test_retry_after_lost_grade_patch_response(
    factory,
    approved_data,
    mock_classroom,
):
    """Avoid writing the grade twice when a successful patch response is lost."""
    remote = mock_classroom["remote_submission"]

    graded_submission = {
        **remote,
        "draftGrade": 90,
        "assignedGrade": 90,
    }

    returned_submission = {
        **graded_submission,
        "state": "RETURNED",
    }

    mock_classroom["get_submission"].side_effect = [
        remote,
        graded_submission,
        graded_submission,
        returned_submission,
    ]

    mock_classroom["patch_grade"].side_effect = TimeoutError(
        "Grade patch response was lost"
    )

    with pytest.raises(GradeReturnError) as error:
        with session_scope(factory) as session:
            GradeService(session).return_grade(
                submission_id=approved_data["submission_id"],
                user_id=approved_data["instructor_id"],
            )

    assert error.value.retryable is True

    mock_classroom["patch_grade"].assert_called_once()
    mock_classroom["return_submission"].assert_not_called()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.APPROVED
        assert submission.approval.id == approved_data["approval_id"]
        assert submission.approval.final_total == 90
        assert submission.approval.returned_at is None

        returned_audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).all()

        assert returned_audits == []

    with session_scope(factory) as session:
        approval = GradeService(session).return_grade(
            submission_id=approved_data["submission_id"],
            user_id=approved_data["instructor_id"],
        )

        assert approval.id == approved_data["approval_id"]
        assert approval.final_total == 90
        assert approval.returned_at is not None

    mock_classroom["patch_grade"].assert_called_once()
    mock_classroom["return_submission"].assert_called_once()

    with session_scope(factory) as session:
        submission = session.get(
            Submission,
            approved_data["submission_id"],
        )

        assert submission.status is SubmissionStatus.RETURNED
        assert submission.approval.id == approved_data["approval_id"]
        assert submission.approval.final_total == 90
        assert submission.approval.returned_at is not None

        returned_audits = session.scalars(
            select(AuditEntry).where(
                AuditEntry.submission_id == submission.id,
                AuditEntry.action == "returned",
            )
        ).all()

        assert len(returned_audits) == 1
