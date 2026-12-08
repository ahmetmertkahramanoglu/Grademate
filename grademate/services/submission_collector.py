"""Service for collecting Google Classroom submissions."""

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from grademate.gateways.classroom import (
    get_student_profile,
    list_turned_in_submissions,
)
from grademate.gateways.drive import download_file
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
from grademate.services.auth import get_user_by_google_id
from grademate.services.token_storage import load_credentials, save_credentials

ROOT = Path(__file__).resolve().parents[2]
FILES_DIR = ROOT / "data" / "files"


class SubmissionCollector:
    """Collect student submissions from Google Classroom."""

    def __init__(
        self,
        session: Session,
        files_dir: Path = FILES_DIR,
    ):
        self.session = session
        self.files_dir = files_dir

    def _get_assignment(
        self,
        assignment_id: int,
        user_id: int,
    ) -> Assignment:
        """Find a published assignment accessible to the instructor."""
        instructor = self.session.get(User, user_id)

        if instructor is None:
            raise ValueError("User not found.")

        if instructor.role is not Role.INSTRUCTOR:
            raise PermissionError("Only instructors can collect submissions.")

        assignment = self.session.scalar(
            select(Assignment)
            .join(Assignment.course)
            .where(
                Assignment.id == assignment_id,
                Course.instructors.any(User.id == user_id),
            )
        )

        if assignment is None:
            raise ValueError("Assignment not found or access denied.")

        if assignment.status is not AssignmentStatus.PUBLISHED:
            raise ValueError("Only published assignments can be synchronized.")

        if not assignment.classroom_coursework_id:
            raise ValueError("Classroom coursework ID is missing.")

        return assignment

    def _get_credentials(self, user_id: int) -> Credentials:
        """Load and refresh the instructor's Google credentials."""
        credentials = load_credentials(user_id)

        if credentials is None:
            raise ValueError("Google credentials not found. Please sign in again.")

        if not credentials.valid:
            if not credentials.refresh_token:
                raise ValueError("Google session expired. Please sign in again.")

            credentials.refresh(Request())
            save_credentials(user_id, credentials)

        return credentials

    def _get_or_create_student(
        self,
        credentials: Credentials,
        course_id: str,
        student_id: str,
    ) -> User:
        """Find or register the student who submitted the assignment."""
        student = get_user_by_google_id(self.session, student_id)

        if student is not None:
            return student

        profile = get_student_profile(
            credentials,
            course_id,
            student_id,
        )

        if profile["google_id"] != student_id:
            raise ValueError("Classroom student ID mismatch.")

        student = User(
            google_id=profile["google_id"],
            display_name=profile["display_name"],
            email=profile["email"],
            role=Role.STUDENT,
        )

        self.session.add(student)
        self.session.flush()

        return student

    def _get_python_attachments(
        self,
        classroom_submission: dict,
    ) -> list[dict]:
        """Extract Python Drive attachments from a Classroom submission."""
        attachments = classroom_submission.get("assignmentSubmission", {}).get("attachments", [])

        python_files = []
        seen_ids = set()

        for attachment in attachments:
            drive_file = attachment.get("driveFile", {})

            file_id = drive_file.get("id")
            file_name = drive_file.get("title", "")

            if not file_id or not file_name.lower().endswith(".py"):
                continue

            if file_id in seen_ids:
                continue

            seen_ids.add(file_id)

            python_files.append(
                {
                    "drive_file_id": file_id,
                    "file_name": file_name,
                }
            )

        return python_files

    def _download_python_file(
        self,
        credentials: Credentials,
        file_id: str,
    ) -> Path:
        """Download a Python file using a safe, unique local filename."""
        content = download_file(credentials, file_id)

        self.files_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        local_path = self.files_dir / f"{uuid4().hex}.py"

        file = local_path.open("xb")

        try:
            with file:
                file.write(content)
        except OSError:
            local_path.unlink(missing_ok=True)
            raise

        return local_path

    def _get_turned_in_at(
        self,
        classroom_submission: dict,
    ) -> datetime | None:
        """Return the latest TURNED_IN timestamp in UTC."""
        timestamps = []

        for history in classroom_submission.get("submissionHistory", []):
            state_history = history.get("stateHistory", {})

            if state_history.get("state") != "TURNED_IN":
                continue

            timestamp = state_history.get("stateTimestamp")

            if timestamp:
                parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))

                timestamps.append(parsed.astimezone(timezone.utc).replace(tzinfo=None))

        return max(timestamps, default=None)

    def _find_existing_submission(
        self,
        assignment_id: int,
        classroom_submission_id: str,
    ) -> Submission | None:
        """Find the latest stored version of a Classroom submission."""
        return self.session.scalar(
            select(Submission)
            .where(
                Submission.assignment_id == assignment_id,
                Submission.classroom_submission_id == classroom_submission_id,
            )
            .order_by(Submission.version.desc())
            .limit(1)
        )

    def _create_submission(
        self,
        credentials: Credentials,
        assignment: Assignment,
        classroom_submission: dict,
        downloaded_paths: list[Path],
        version: int = 1,
    ) -> Submission:
        """Create a submission and its downloaded file records."""
        student = self._get_or_create_student(
            credentials,
            assignment.course.classroom_course_id,
            classroom_submission["userId"],
        )

        submission = Submission(
            assignment=assignment,
            student=student,
            classroom_submission_id=classroom_submission["id"],
            version=version,
            turned_in_at=self._get_turned_in_at(classroom_submission),
            is_late=classroom_submission.get("late", False),
            anon_id=uuid4().hex,
            status=SubmissionStatus.EVALUATING,
        )

        self.session.add(submission)

        attachments = self._get_python_attachments(classroom_submission)

        for attachment in attachments:
            local_path = self._download_python_file(
                credentials,
                attachment["drive_file_id"],
            )

            downloaded_paths.append(local_path)

            submission.files.append(
                SubmissionFile(
                    drive_file_id=attachment["drive_file_id"],
                    file_name=attachment["file_name"],
                    local_path=str(local_path),
                )
            )

        self.session.flush()

        return submission

    def collect(
        self,
        assignment_id: int,
        user_id: int,
    ) -> list[Submission]:
        """Collect new submissions and detect resubmissions."""
        assignment = self._get_assignment(assignment_id, user_id)
        credentials = self._get_credentials(user_id)

        classroom_submissions = list_turned_in_submissions(
            credentials,
            assignment.course.classroom_course_id,
            assignment.classroom_coursework_id,
        )

        collected = []
        downloaded_paths = []

        connection = self.session.connection()

        if connection.dialect.name == "sqlite":
            dbapi_connection = connection.connection.driver_connection

            if not dbapi_connection.in_transaction:
                connection.exec_driver_sql("BEGIN")

        try:
            with self.session.begin_nested():
                for item in classroom_submissions:
                    if item.get("state") != "TURNED_IN":
                        continue

                    existing = self._find_existing_submission(
                        assignment.id,
                        item["id"],
                    )

                    version = 1

                    if existing is not None:
                        turned_in_at = self._get_turned_in_at(item)

                        if turned_in_at is None:
                            continue

                        if existing.turned_in_at is None:
                            continue

                        if turned_in_at <= existing.turned_in_at:
                            continue

                        version = existing.version + 1

                        if existing.status is not SubmissionStatus.RETURNED:
                            existing.status = SubmissionStatus.SUPERSEDED

                    submission = self._create_submission(
                        credentials,
                        assignment,
                        item,
                        downloaded_paths,
                        version=version,
                    )

                    collected.append(submission)

        except Exception:
            for path in downloaded_paths:
                path.unlink(missing_ok=True)

            raise

        if downloaded_paths:
            paths_key = "submission_collector_pending_paths"
            committed_key = "submission_collector_committed"
            listeners_key = "submission_collector_listeners"

            if not self.session.info.get(listeners_key):

                def mark_committed(session):
                    if not session.in_nested_transaction():
                        session.info[committed_key] = True

                def cleanup_files(session, transaction):
                    if transaction.parent is not None:
                        return

                    paths = session.info.pop(paths_key, [])
                    committed = session.info.pop(
                        committed_key,
                        False,
                    )

                    if not committed:
                        for path in paths:
                            path.unlink(missing_ok=True)

                event.listen(
                    self.session,
                    "after_commit",
                    mark_committed,
                )

                event.listen(
                    self.session,
                    "after_transaction_end",
                    cleanup_files,
                )

                self.session.info[listeners_key] = True

            self.session.info.setdefault(
                paths_key,
                [],
            ).extend(downloaded_paths)

        return collected
