"""Database models for GradeMate (SDD Figure 4, domain class diagram).

Each class below is one table in the SQLite database. SQLAlchemy reads the type
hints (Mapped[...]) to create the columns, and relationship() lets us move from
one object to the related ones (for example assignment.criteria).
"""

import enum
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, Enum, ForeignKey, String, Table, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Parent of every model; holds the list of tables."""


# ---------------------------------------------------------------------------
# Enums: the fixed sets of values used for roles and statuses
# ---------------------------------------------------------------------------


class Role(enum.Enum):
    INSTRUCTOR = "instructor"
    STUDENT = "student"


class AssignmentStatus(enum.Enum):
    # SDD Figure 16: Draft -> Published -> Grading -> Completed
    DRAFT = "draft"
    PUBLISHED = "published"
    GRADING = "grading"
    COMPLETED = "completed"


class SubmissionStatus(enum.Enum):
    # SDD Figure 15: the life of one submission
    NOT_SUBMITTED = "not_submitted"
    EVALUATING = "evaluating"
    READY_FOR_REVIEW = "ready_for_review"
    NEEDS_MANUAL_REVIEW = "needs_manual_review"
    APPROVED = "approved"
    RETURNED = "returned"
    SUPERSEDED = "superseded"


class TestOutcome(enum.Enum):
    __test__ = False  # tells pytest this is not a test class

    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    TIMEOUT = "timeout"


# ---------------------------------------------------------------------------
# People and courses
# ---------------------------------------------------------------------------

# A course can have several instructors and an instructor can teach several
# courses, so this many-to-many link needs its own small table.
course_instructors = Table(
    "course_instructors",
    Base.metadata,
    Column("course_id", ForeignKey("courses.id"), primary_key=True),
    Column("user_id", ForeignKey("users.id"), primary_key=True),
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    google_id: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(Enum(Role))

    courses: Mapped[list["Course"]] = relationship(
        secondary=course_instructors, back_populates="instructors"
    )
    submissions: Mapped[list["Submission"]] = relationship(back_populates="student")


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    classroom_course_id: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    section: Mapped[str] = mapped_column(String(255), default="")

    instructors: Mapped[list[User]] = relationship(
        secondary=course_instructors, back_populates="courses"
    )
    assignments: Mapped[list["Assignment"]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# Assignments, rubric and test cases
# ---------------------------------------------------------------------------


class Assignment(Base):
    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"))
    # Empty until the assignment is published to Classroom (step 10)
    classroom_coursework_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    due_at: Mapped[datetime | None]
    max_points: Mapped[int]
    status: Mapped[AssignmentStatus] = mapped_column(
        Enum(AssignmentStatus), default=AssignmentStatus.DRAFT
    )

    course: Mapped[Course] = relationship(back_populates="assignments")
    criteria: Mapped[list["RubricCriterion"]] = relationship(
        back_populates="assignment",
        cascade="all, delete-orphan",
        order_by="RubricCriterion.position",
    )
    test_cases: Mapped[list["TestCase"]] = relationship(
        back_populates="assignment", cascade="all, delete-orphan"
    )
    submissions: Mapped[list["Submission"]] = relationship(back_populates="assignment")

    def rubric_is_valid(self) -> bool:
        """At least one criterion, and the criterion points add up to max_points."""
        if not self.criteria:
            return False
        return sum(c.max_points for c in self.criteria) == self.max_points


class RubricCriterion(Base):
    __tablename__ = "rubric_criteria"

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    max_points: Mapped[int]
    position: Mapped[int] = mapped_column(default=0)  # order on the screen

    assignment: Mapped[Assignment] = relationship(back_populates="criteria")


class TestCase(Base):
    __tablename__ = "test_cases"
    __test__ = False  # tells pytest this is not a test class

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"))
    input: Mapped[str] = mapped_column(Text, default="")  # given to the program on stdin
    expected_output: Mapped[str] = mapped_column(Text)
    hidden: Mapped[bool] = mapped_column(default=False)  # hidden tests are not shown to students

    assignment: Mapped[Assignment] = relationship(back_populates="test_cases")


# ---------------------------------------------------------------------------
# Submissions and what happens to them
# ---------------------------------------------------------------------------


class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"))
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    classroom_submission_id: Mapped[str] = mapped_column(String(64))
    # A resubmission gets version + 1; the old row becomes SUPERSEDED
    version: Mapped[int] = mapped_column(default=1)
    turned_in_at: Mapped[datetime | None]
    is_late: Mapped[bool] = mapped_column(default=False)
    # Random id used instead of the student's name when talking to the AI
    anon_id: Mapped[str] = mapped_column(String(32))
    status: Mapped[SubmissionStatus] = mapped_column(
        Enum(SubmissionStatus), default=SubmissionStatus.NOT_SUBMITTED
    )

    assignment: Mapped[Assignment] = relationship(back_populates="submissions")
    student: Mapped[User] = relationship(back_populates="submissions")
    files: Mapped[list["SubmissionFile"]] = relationship(
        back_populates="submission", cascade="all, delete-orphan"
    )
    test_results: Mapped[list["TestResult"]] = relationship(
        back_populates="submission", cascade="all, delete-orphan"
    )
    proposals: Mapped[list["Proposal"]] = relationship(
        back_populates="submission",
        cascade="all, delete-orphan",
        order_by="Proposal.created_at",
    )
    approval: Mapped["Approval | None"] = relationship(
        back_populates="submission", cascade="all, delete-orphan"
    )


class SubmissionFile(Base):
    __tablename__ = "submission_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"))
    drive_file_id: Mapped[str] = mapped_column(String(128))
    file_name: Mapped[str] = mapped_column(String(255))
    local_path: Mapped[str] = mapped_column(String(512))  # where the downloaded copy is stored

    submission: Mapped[Submission] = relationship(back_populates="files")


class TestResult(Base):
    __tablename__ = "test_results"
    __test__ = False  # tells pytest this is not a test class

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"))
    test_case_id: Mapped[int] = mapped_column(ForeignKey("test_cases.id"))
    outcome: Mapped[TestOutcome] = mapped_column(Enum(TestOutcome))
    stdout: Mapped[str] = mapped_column(Text, default="")
    duration_ms: Mapped[int] = mapped_column(default=0)

    submission: Mapped[Submission] = relationship(back_populates="test_results")
    test_case: Mapped[TestCase] = relationship()


class Proposal(Base):
    """The AI's suggested grade for one submission."""

    __tablename__ = "proposals"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"))
    total: Mapped[float] = mapped_column(default=0.0)
    feedback: Mapped[str] = mapped_column(Text, default="")
    error_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    is_valid: Mapped[bool] = mapped_column(default=False)
    # Filled when the submission must go to manual review (e.g. "prompt injection")
    manual_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)

    submission: Mapped[Submission] = relationship(back_populates="proposals")
    scores: Mapped[list["CriterionScore"]] = relationship(
        back_populates="proposal", cascade="all, delete-orphan"
    )


class CriterionScore(Base):
    """The AI's score and reason for one rubric criterion."""

    __tablename__ = "criterion_scores"

    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id"))
    criterion_id: Mapped[int] = mapped_column(ForeignKey("rubric_criteria.id"))
    score: Mapped[float]
    justification: Mapped[str] = mapped_column(Text, default="")

    proposal: Mapped[Proposal] = relationship(back_populates="scores")
    criterion: Mapped[RubricCriterion] = relationship()


class Approval(Base):
    """The instructor's final decision; only this reaches Classroom."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"), unique=True)
    approved_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    final_total: Mapped[float]
    final_feedback: Mapped[str] = mapped_column(Text, default="")
    approved_at: Mapped[datetime] = mapped_column(default=utc_now)
    returned_at: Mapped[datetime | None]  # set when the grade is written back (step 17)

    submission: Mapped[Submission] = relationship(back_populates="approval")
    approved_by: Mapped[User] = relationship()


class AuditEntry(Base):
    """One line of history: what changed, by whom, when (for contested grades)."""

    __tablename__ = "audit_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int | None] = mapped_column(ForeignKey("submissions.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(64))  # e.g. "proposal_created", "approved"
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class SessionHandoff(Base):
    """Short-lived, single-use authentication handoff."""

    __tablename__ = "session_handoffs"

    token_hash: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    expires_at: Mapped[int] = mapped_column(index=True)