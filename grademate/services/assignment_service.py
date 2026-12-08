"""Service for publishing assignments to Google Classroom."""

from datetime import timedelta, timezone

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from grademate.config import load_settings
from grademate.gateways.classroom import create_coursework
from grademate.models.domain import (
    Assignment,
    AssignmentStatus,
    Course,
    Role,
    User,
)
from grademate.services.token_storage import (
    load_credentials,
    save_credentials,
)


class AssignmentService:
    """Manage assignment publishing operations."""

    def __init__(self, session: Session):
        self.session = session

    def _get_publishable_assignment(
        self,
        assignment_id: int,
        user_id: int,
    ) -> Assignment:
        """Validate assignment ownership and publishing requirements."""
        instructor = self.session.get(User, user_id)

        if instructor is None:
            raise ValueError("User not found.")

        if instructor.role is not Role.INSTRUCTOR:
            raise PermissionError("Only instructors can publish assignments.")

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

        if assignment.status is not AssignmentStatus.DRAFT:
            raise ValueError("Only draft assignments can be published.")

        if assignment.classroom_coursework_id is not None:
            raise ValueError("Assignment has already been published to Classroom.")

        if assignment.course.classroom_course_id.startswith("demo-course"):
            raise ValueError("Demo course assignments cannot be published.")

        if not assignment.rubric_is_valid():
            total_points = sum(criterion.max_points for criterion in assignment.criteria)

            difference = assignment.max_points - total_points

            raise ValueError(f"Invalid rubric. Point difference: {difference}.")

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

    def _build_coursework(self, assignment: Assignment) -> dict:
        """Convert a local assignment into Classroom API data."""
        settings = load_settings()

        feedback_url = f"{settings.public_base_url}/Feedback"

        description = (f"{assignment.description or ''}\n\nYour feedback: {feedback_url}").strip()

        coursework = {
            "title": assignment.title,
            "description": description,
            "workType": "ASSIGNMENT",
            "state": "PUBLISHED",
            "maxPoints": assignment.max_points,
        }

        if assignment.due_at is not None:
            due_at = assignment.due_at

            if due_at.tzinfo is None:
                due_at = due_at.replace(tzinfo=timezone(timedelta(hours=3)))

            due_at = due_at.astimezone(timezone.utc)

            coursework["dueDate"] = {
                "year": due_at.year,
                "month": due_at.month,
                "day": due_at.day,
            }

            coursework["dueTime"] = {
                "hours": due_at.hour,
                "minutes": due_at.minute,
                "seconds": due_at.second,
            }

        return coursework

    def publish(
        self,
        assignment_id: int,
        user_id: int,
    ) -> Assignment:
        """Publish a draft assignment to Google Classroom."""
        assignment = self._get_publishable_assignment(
            assignment_id,
            user_id,
        )

        credentials = self._get_credentials(user_id)
        coursework = self._build_coursework(assignment)

        result = create_coursework(
            credentials,
            assignment.course.classroom_course_id,
            coursework,
        )

        classroom_id = result.get("id")

        if not classroom_id:
            raise RuntimeError("Classroom did not return a coursework ID.")

        assignment.classroom_coursework_id = classroom_id
        assignment.status = AssignmentStatus.PUBLISHED

        self.session.flush()

        return assignment
