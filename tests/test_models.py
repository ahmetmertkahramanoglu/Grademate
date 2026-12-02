import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from grademate.db import init_db, make_engine, make_session_factory, session_scope
from grademate.models.domain import (
    Approval,
    Assignment,
    AssignmentStatus,
    Course,
    CriterionScore,
    Proposal,
    Role,
    RubricCriterion,
    Submission,
    SubmissionStatus,
    TestCase,
    TestOutcome,
    TestResult,
    User,
)


@pytest.fixture
def factory():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    yield make_session_factory(engine)
    engine.dispose()


def add_sample_data(session):
    teacher = User(google_id="g-1", email="t@example.com", display_name="Teacher",
                   role=Role.INSTRUCTOR)
    student = User(google_id="g-2", email="s@example.com", display_name="Student",
                   role=Role.STUDENT)
    course = Course(classroom_course_id="c-1", name="Programming 101", instructors=[teacher])
    assignment = Assignment(
        course=course,
        title="Factorial",
        max_points=10,
        criteria=[
            RubricCriterion(name="Correctness", max_points=7, position=0),
            RubricCriterion(name="Readability", max_points=3, position=1),
        ],
        test_cases=[TestCase(input="5\n", expected_output="120\n")],
    )
    submission = Submission(assignment=assignment, student=student,
                            classroom_submission_id="s-1", anon_id="anon-1")
    session.add_all([teacher, student, course, assignment, submission])
    return teacher, assignment, submission


def test_assignment_saved_and_read_back(factory):
    with session_scope(factory) as s:
        add_sample_data(s)

    with session_scope(factory) as s:
        assignment = s.scalars(select(Assignment)).one()
        assert assignment.title == "Factorial"
        assert assignment.status is AssignmentStatus.DRAFT
        assert [c.name for c in assignment.criteria] == ["Correctness", "Readability"]
        assert assignment.course.instructors[0].display_name == "Teacher"
        assert assignment.test_cases[0].expected_output == "120\n"


def test_rubric_is_valid(factory):
    with session_scope(factory) as s:
        _, assignment, _ = add_sample_data(s)
        assert assignment.rubric_is_valid()

        assignment.max_points = 20  # criteria still add up to 10
        assert not assignment.rubric_is_valid()

        assert not Assignment(title="Empty", max_points=0).rubric_is_valid()


def test_full_submission_flow(factory):
    with session_scope(factory) as s:
        teacher, assignment, submission = add_sample_data(s)
        s.flush()  # gives the rows their ids

        submission.status = SubmissionStatus.EVALUATING
        submission.test_results.append(
            TestResult(test_case=assignment.test_cases[0], outcome=TestOutcome.PASSED)
        )
        submission.proposals.append(
            Proposal(
                total=9,
                is_valid=True,
                error_tags=["naming"],
                scores=[
                    CriterionScore(criterion=assignment.criteria[0], score=7),
                    CriterionScore(criterion=assignment.criteria[1], score=2),
                ],
            )
        )
        submission.status = SubmissionStatus.READY_FOR_REVIEW
        submission.approval = Approval(approved_by=teacher, final_total=9)
        submission.status = SubmissionStatus.APPROVED

    with session_scope(factory) as s:
        sub = s.scalars(select(Submission)).one()
        assert sub.status is SubmissionStatus.APPROVED
        assert sub.test_results[0].outcome is TestOutcome.PASSED
        assert sub.proposals[0].error_tags == ["naming"]
        assert sum(sc.score for sc in sub.proposals[0].scores) == 9
        assert sub.approval.approved_by.role is Role.INSTRUCTOR
        assert sub.approval.returned_at is None


def test_duplicate_google_id_rejected(factory):
    with pytest.raises(IntegrityError):
        with session_scope(factory) as s:
            s.add(User(google_id="same", email="a@x", display_name="A", role=Role.STUDENT))
            s.add(User(google_id="same", email="b@x", display_name="B", role=Role.STUDENT))


def test_file_database_creates_folder(tmp_path):
    db_file = tmp_path / "data" / "grademate.db"
    engine = make_engine(f"sqlite:///{db_file}")
    init_db(engine)
    engine.dispose()
    assert db_file.exists()
