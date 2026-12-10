"""Service for approving and returning student grades."""

import math
import socket
import ssl
from datetime import datetime, timezone

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError
from httplib2 import ServerNotFoundError
from sqlalchemy import select
from sqlalchemy.orm import Session

from grademate.gateways.classroom import (
    get_coursework,
    get_submission,
    patch_grade,
    return_submission,
)
from grademate.models.domain import (
    Approval,
    Assignment,
    AssignmentStatus,
    AuditEntry,
    Course,
    Role,
    Submission,
    SubmissionStatus,
    User,
)
from grademate.services.token_storage import (
    load_credentials,
    save_credentials,
)


class GradeReturnError(RuntimeError):
    """Raised when a Classroom grade return operation fails."""

    def __init__(
        self,
        message: str,
        retryable: bool = False,
    ):
        super().__init__(message)
        self.retryable = retryable

class GradeService:
    """Manage instructor approval and grade return operations."""

    def __init__(self, session: Session):
        self.session = session

    def _get_authorized_submission(
        self,
        submission_id: int,
        user_id: int,
    ) -> Submission:
        """Validate instructor role and access to the submission."""
        instructor = self.session.get(User, user_id)

        if instructor is None:
            raise ValueError("User not found.")

        if instructor.role is not Role.INSTRUCTOR:
            raise PermissionError(
                "Only instructors can manage grades."
            )

        submission = self.session.scalar(
            select(Submission)
            .join(Submission.assignment)
            .join(Assignment.course)
            .where(
                Submission.id == submission_id,
                Course.instructors.any(User.id == user_id),
            )
        )

        if submission is None:
            raise ValueError(
                "Submission not found or access denied."
            )

        assignment = submission.assignment

        if assignment.status not in (
            AssignmentStatus.PUBLISHED,
            AssignmentStatus.GRADING,
        ):
            raise ValueError(
                "Assignment is not available for grading."
            )

        if not assignment.classroom_coursework_id:
            raise ValueError(
                "Assignment has not been published to Classroom."
            )

        if assignment.course.classroom_course_id.startswith(
            "demo-course"
        ):
            raise ValueError(
                "Demo course submissions cannot be graded."
            )

        return submission

    def _ensure_latest_version(
        self,
        submission: Submission,
    ) -> None:
        """Reject outdated versions of a student submission."""
        newer_submission = self.session.scalar(
            select(Submission.id)
            .where(
                Submission.assignment_id == submission.assignment_id,
                Submission.student_id == submission.student_id,
                Submission.version > submission.version,
            )
            .limit(1)
        )

        if newer_submission is not None:
            raise ValueError(
                "A newer submission version exists."
            )

    def _validate_scores(
        self,
        submission: Submission,
        scores: dict[int, float],
    ) -> dict[int, float]:
        """Validate instructor scores against the assignment rubric."""
        assignment = submission.assignment

        if not assignment.rubric_is_valid():
            raise ValueError("Assignment rubric is invalid.")

        criteria = {
            criterion.id: criterion
            for criterion in assignment.criteria
        }

        if set(scores) != set(criteria):
            raise ValueError(
                "Scores must include every rubric criterion exactly once."
            )

        validated_scores = {}

        for criterion_id, score in scores.items():
            criterion = criteria[criterion_id]

            if isinstance(score, bool) or not isinstance(
                score, (int, float)
            ):
                raise ValueError(
                    f"Invalid score for {criterion.name}."
                )

            score = float(score)

            if not math.isfinite(score):
                raise ValueError(
                    f"Invalid score for {criterion.name}."
                )

            if not 0 <= score <= criterion.max_points:
                raise ValueError(
                    f"Score for {criterion.name} must be between "
                    f"0 and {criterion.max_points}."
                )

            validated_scores[criterion_id] = score

        return validated_scores

    def approve(
        self,
        submission_id: int,
        scores: dict[int, float],
        feedback: str,
        user_id: int,
    ) -> Approval:
        """Save an instructor's final grading decision."""
        submission = self._get_authorized_submission(
            submission_id,
            user_id,
        )

        self._ensure_latest_version(submission)

        if submission.status not in (
            SubmissionStatus.READY_FOR_REVIEW,
            SubmissionStatus.NEEDS_MANUAL_REVIEW,
        ):
            raise ValueError(
                "Submission is not ready for approval."
            )

        if submission.approval is not None:
            raise ValueError(
                "Submission has already been approved."
            )

        if not isinstance(feedback, str):
            raise ValueError("Feedback must be a string.")

        proposal = max(
            submission.proposals,
            key=lambda item: (item.created_at, item.id),
            default=None,
        )

        if submission.status is SubmissionStatus.READY_FOR_REVIEW:
            if proposal is None or not proposal.is_valid:
                raise ValueError(
                    "A valid AI proposal is required."
                )

        validated_scores = self._validate_scores(
            submission,
            scores,
        )

        final_total = math.fsum(validated_scores.values())

        if not 0 <= final_total <= submission.assignment.max_points:
            raise ValueError(
                "Final total is outside the allowed range."
            )

        previous_status = submission.status.value

        ai_scores = {}

        if proposal is not None:
            ai_scores = {
                str(score.criterion_id): score.score
                for score in proposal.scores
            }

        approval = Approval(
            approved_by_id=user_id,
            final_total=final_total,
            final_feedback=feedback,
        )

        submission.approval = approval
        submission.status = SubmissionStatus.APPROVED

        self.session.add(
            AuditEntry(
                submission_id=submission.id,
                user_id=user_id,
                action="approved",
                details={
                    "submission_version": submission.version,
                    "previous_status": previous_status,
                    "proposal_id": proposal.id if proposal else None,
                    "ai_scores": ai_scores,
                    "ai_total": proposal.total if proposal else None,
                    "ai_feedback": proposal.feedback if proposal else None,
                    "final_scores": {
                        str(criterion_id): score
                        for criterion_id, score in validated_scores.items()
                    },
                    "final_total": final_total,
                    "final_feedback": feedback,
                },
            )
        )

        self.session.flush()

        return approval


    def approve_batch(
        self,
        submission_ids: list[int],
        user_id: int,
    ) -> list[Approval]:
        """Approve multiple submissions using their valid AI proposals."""
        if not submission_ids:
            raise ValueError("No submissions selected.")

        if len(submission_ids) != len(set(submission_ids)):
            raise ValueError("Duplicate submission IDs are not allowed.")

        approvals = []

        # Ensure SQLite has an active outer transaction before SAVEPOINT.
        connection = self.session.connection()

        if connection.dialect.name == "sqlite":
            raw_connection = connection.connection.driver_connection

            if not raw_connection.in_transaction:
                connection.exec_driver_sql("BEGIN")

        with self.session.begin_nested():
            for submission_id in submission_ids:
                submission = self._get_authorized_submission(
                    submission_id,
                    user_id,
                )

                self._ensure_latest_version(submission)

                if submission.status is not SubmissionStatus.READY_FOR_REVIEW:
                    raise ValueError(
                        f"Submission {submission_id} is not eligible "
                        "for batch approval."
                    )

                proposal = max(
                    submission.proposals,
                    key=lambda item: (item.created_at, item.id),
                    default=None,
                )

                if proposal is None or not proposal.is_valid:
                    raise ValueError(
                        f"Submission {submission_id} has no valid AI proposal."
                    )

                scores = {
                    score.criterion_id: score.score
                    for score in proposal.scores
                }

                if len(scores) != len(proposal.scores):
                    raise ValueError(
                        f"Submission {submission_id} has duplicate criterion scores."
                    )

                approval = self.approve(
                    submission_id=submission_id,
                    scores=scores,
                    feedback=proposal.feedback,
                    user_id=user_id,
                )

                approvals.append(approval)

        return approvals

    def _get_credentials(self, user_id: int) -> Credentials:
        """Load and refresh the instructor's Google credentials."""
        credentials = load_credentials(user_id)

        if credentials is None:
            raise ValueError(
                "Google credentials not found. Please sign in again."
            )

        if not credentials.valid:
            if not credentials.refresh_token:
                raise ValueError(
                    "Google session expired. Please sign in again."
                )

            credentials.refresh(Request())
            save_credentials(user_id, credentials)

        return credentials

    def _ensure_remote_submission_version(
        self,
        submission: Submission,
        classroom_submission: dict,
    ) -> None:
        """Verify that the remote submission matches the approved version."""
        timestamps = []

        for history in classroom_submission.get("submissionHistory", []):
            state_history = history.get("stateHistory", {})

            if state_history.get("state") != "TURNED_IN":
                continue

            timestamp = state_history.get("stateTimestamp")

            if timestamp:
                parsed = datetime.fromisoformat(
                    timestamp.replace("Z", "+00:00")
                )

                timestamps.append(
                    parsed.astimezone(timezone.utc).replace(tzinfo=None)
                )

        remote_turned_in_at = max(timestamps, default=None)
        local_turned_in_at = submission.turned_in_at

        if remote_turned_in_at is None or local_turned_in_at is None:
            raise ValueError(
                "Submission version could not be verified."
            )

        if local_turned_in_at.tzinfo is not None:
            local_turned_in_at = local_turned_in_at.astimezone(
                timezone.utc
            ).replace(tzinfo=None)

        if remote_turned_in_at != local_turned_in_at:
            raise ValueError(
                "Classroom submission version has changed. "
                "Synchronize submissions before returning the grade."
            )

    def _validate_remote_coursework(
        self,
        submission: Submission,
        coursework: dict,
    ) -> None:
        """Verify that the Classroom assignment is eligible for grading."""
        assignment = submission.assignment

        if coursework.get("id") != assignment.classroom_coursework_id:
            raise ValueError("Classroom coursework ID mismatch.")

        if coursework.get("courseId") != assignment.course.classroom_course_id:
            raise ValueError("Classroom course ID mismatch.")

        if coursework.get("associatedWithDeveloper") is not True:
            raise ValueError(
                "Only GradeMate-created coursework can be graded."
            )

        if coursework.get("state") != "PUBLISHED":
            raise ValueError(
                "Classroom coursework is not published."
            )

        if coursework.get("maxPoints") != assignment.max_points:
            raise ValueError(
                "Classroom maximum points do not match the local assignment."
            )

    def _validate_remote_submission(
        self,
        submission: Submission,
        classroom_submission: dict,
    ) -> None:
        """Verify the identity and version of a Classroom submission."""
        if classroom_submission.get("id") != submission.classroom_submission_id:
            raise ValueError("Classroom submission ID mismatch.")

        if (
            classroom_submission.get("courseId")
            != submission.assignment.course.classroom_course_id
        ):
            raise ValueError("Classroom course ID mismatch.")

        if (
            classroom_submission.get("courseWorkId")
            != submission.assignment.classroom_coursework_id
        ):
            raise ValueError("Classroom coursework ID mismatch.")

        if classroom_submission.get("userId") != submission.student.google_id:
            raise ValueError("Classroom student ID mismatch.")

        self._ensure_remote_submission_version(
            submission,
            classroom_submission,
        )

    def _return_grade(
        self,
        submission_id: int,
        user_id: int,
    ) -> Approval:
        """Return an instructor-approved grade to Google Classroom."""
        submission = self._get_authorized_submission(
            submission_id,
            user_id,
        )

        self._ensure_latest_version(submission)

        approval = submission.approval

        if approval is None:
            raise ValueError(
                "An instructor approval is required before returning grades."
            )

        if submission.status is SubmissionStatus.RETURNED:
            return approval

        if submission.status is not SubmissionStatus.APPROVED:
            raise ValueError(
                "Only approved submissions can be returned."
            )

        assignment = submission.assignment
        grade = approval.final_total

        if not math.isfinite(grade):
            raise ValueError("Approved grade is invalid.")

        if not 0 <= grade <= assignment.max_points:
            raise ValueError(
                "Approved grade is outside the allowed range."
            )

        credentials = self._get_credentials(user_id)

        course_id = assignment.course.classroom_course_id
        coursework_id = assignment.classroom_coursework_id
        classroom_submission_id = submission.classroom_submission_id

        coursework = get_coursework(
            credentials,
            course_id,
            coursework_id,
        )

        self._validate_remote_coursework(
            submission,
            coursework,
        )

        remote_submission = get_submission(
            credentials,
            course_id,
            coursework_id,
            classroom_submission_id,
        )

        self._validate_remote_submission(
            submission,
            remote_submission,
        )

        remote_state = remote_submission.get("state")
        already_returned = remote_state == "RETURNED"

        if already_returned:
            if remote_submission.get("assignedGrade") != grade:
                raise ValueError(
                    "Classroom already contains a different returned grade."
                )

        elif remote_state == "TURNED_IN":
            if (
                remote_submission.get("draftGrade") != grade
                or remote_submission.get("assignedGrade") != grade
            ):
                patch_grade(
                    credentials,
                    course_id,
                    coursework_id,
                    classroom_submission_id,
                    grade,
                )

            remote_submission = get_submission(
                credentials,
                course_id,
                coursework_id,
                classroom_submission_id,
            )

            self._validate_remote_submission(
                submission,
                remote_submission,
            )

            if remote_submission.get("state") != "TURNED_IN":
                raise ValueError(
                    "Classroom submission state has changed."
                )

            if (
                remote_submission.get("draftGrade") != grade
                or remote_submission.get("assignedGrade") != grade
            ):
                raise GradeReturnError(
    "Classroom grade could not be verified. Please try again.",
    retryable=True,
)

            return_submission(
                credentials,
                course_id,
                coursework_id,
                classroom_submission_id,
            )

            remote_submission = get_submission(
                credentials,
                course_id,
                coursework_id,
                classroom_submission_id,
            )

            self._validate_remote_submission(
                submission,
                remote_submission,
            )

            if remote_submission.get("state") != "RETURNED":
                raise GradeReturnError(
    "Classroom submission return could not be verified. "
    "Please try again.",
    retryable=True,
)

            if remote_submission.get("assignedGrade") != grade:
                raise GradeReturnError(
    "Returned Classroom grade does not match the approved grade.",
    retryable=False,
)

        else:
            raise ValueError(
                "Classroom submission is not eligible for grade return."
            )

        submission.status = SubmissionStatus.RETURNED
        approval.returned_at = datetime.now(timezone.utc)

        self.session.add(
            AuditEntry(
                submission_id=submission.id,
                user_id=user_id,
                action="returned",
                details={
                    "submission_version": submission.version,
                    "approval_id": approval.id,
                    "final_total": grade,
                    "classroom_coursework_id": coursework_id,
                    "classroom_submission_id": classroom_submission_id,
                    "already_returned": already_returned,
                },
            )
        )

        self.session.flush()

        return approval

    def _classify_api_error(
        self,
        error: HttpError,
    ) -> GradeReturnError:
        """Convert Classroom API errors into safe user-facing errors."""
        status = error.resp.status

        if status == 401:
            return GradeReturnError(
                "Google session expired. Please sign in again."
            )

        if status == 403:
            return GradeReturnError(
                "Permission denied by Google Classroom."
            )

        if status == 404:
            return GradeReturnError(
                "Classroom assignment or submission was not found."
            )

        if status == 429:
            return GradeReturnError(
                "Google Classroom rate limit exceeded. Try again later.",
                retryable=True,
            )

        if 500 <= status <= 599:
            return GradeReturnError(
                "Google Classroom is temporarily unavailable. Try again later.",
                retryable=True,
            )

        return GradeReturnError(
            "Google Classroom rejected the grade return operation."
        )

    def return_grade(
        self,
        submission_id: int,
        user_id: int,
    ) -> Approval:
        """Return an approved grade with safe API error handling."""
        if self.session.in_transaction():
            raise ValueError(
                "Grade return requires a fresh session. "
                "Commit the approval before returning the grade."
            )

        try:
            return self._return_grade(
                submission_id,
                user_id,
            )

        except HttpError as error:
            raise self._classify_api_error(error) from None

        except RefreshError:
            raise GradeReturnError(
                "Google session could not be refreshed. "
                "Please sign in again."
            ) from None

        except (
            TransportError,
            ConnectionError,
            TimeoutError,
            socket.gaierror,
            ssl.SSLError,
            ServerNotFoundError,
        ):
            raise GradeReturnError(
                "Classroom operation could not be confirmed. "
                "Please try again.",
                retryable=True,
            ) from None