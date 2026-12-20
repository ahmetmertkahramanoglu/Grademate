import itertools
import json

import pytest
from sqlalchemy import select

from grademate.config import Settings
from grademate.db import init_db, make_engine, make_session_factory, session_scope
from grademate.models.domain import (
    Assignment,
    AuditEntry,
    Course,
    Role,
    RubricCriterion,
    Submission,
    SubmissionFile,
    SubmissionStatus,
    TestCase,
    TestOutcome,
    User,
)
from grademate.services.evaluation import EvaluationService, RetryPolicy
from grademate.services.evaluation_queue import (
    MAX_FAILURES,
    build_evaluator,
    evaluate_pending,
    make_evaluation_job,
    pending_submission_ids,
)
from grademate.services.llm import LLMUnavailable
from grademate.services.sandbox import SandboxResult


class FakeRunner:
    def run(self, code, stdin, expected):
        return SandboxResult(TestOutcome.PASSED, expected, 5)


class FakeLLM:
    def __init__(self):
        self.calls = 0

    def complete(self, prompt):
        self.calls += 1
        return json.dumps({
            "scores": [
                {"criterion": "Correctness", "score": 6, "justification": "ok"},
                {"criterion": "Readability", "score": 3, "justification": "ok"},
            ],
            "feedback": "Good work.",
            "error_tags": [],
        })


class BrokenEvaluator:
    """Fails like EvaluationService does when Docker is not running."""

    def __init__(self, fail_ids=None):
        self.fail_ids, self.seen = fail_ids, []

    def evaluate(self, session, submission):
        self.seen.append(submission.id)
        # A change that must be rolled back with the failed session
        submission.status = SubmissionStatus.READY_FOR_REVIEW
        if self.fail_ids is None or submission.id in self.fail_ids:
            raise ConnectionError("Docker is not running")


@pytest.fixture
def factory():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def service():
    return EvaluationService(
        llm=FakeLLM(), runner=FakeRunner(), retry=RetryPolicy(3, 0), sleep=lambda s: None
    )


_unique = itertools.count()


def add_submissions(factory, tmp_path, count, status=SubmissionStatus.EVALUATING):
    with session_scope(factory) as s:
        course = Course(classroom_course_id=f"c{next(_unique)}", name="C")
        assignment = Assignment(
            title="Factorial",
            max_points=10,
            course=course,
            criteria=[
                RubricCriterion(name="Correctness", max_points=7, position=0),
                RubricCriterion(name="Readability", max_points=3, position=1),
            ],
            test_cases=[TestCase(input="", expected_output="120")],
        )
        ids = []
        for _ in range(count):
            i = next(_unique)
            path = tmp_path / f"s{i}.py"
            path.write_text("print(120)\n", encoding="utf-8")
            student = User(
                google_id=f"g{i}", email=f"s{i}@x.com", display_name=f"S {i}", role=Role.STUDENT
            )
            sub = Submission(
                assignment=assignment,
                student=student,
                classroom_submission_id=f"cs{i}",
                anon_id=f"a{i}",
                status=status,
                files=[SubmissionFile(drive_file_id=f"d{i}", file_name="main.py",
                                      local_path=str(path))],
            )
            s.add(sub)
            s.flush()
            ids.append(sub.id)
        return ids


def statuses(factory):
    with session_scope(factory) as s:
        return {sub.id: sub.status for sub in s.scalars(select(Submission))}


def test_pending_submissions_are_evaluated(factory, tmp_path, service):
    ids = add_submissions(factory, tmp_path, 3)

    report = evaluate_pending(factory, service)

    assert report.evaluated == 3 and report.failed == 0
    assert set(statuses(factory).values()) == {SubmissionStatus.READY_FOR_REVIEW}
    with session_scope(factory) as s:
        assert pending_submission_ids(s) == []
        assert len(s.get(Submission, ids[0]).proposals) == 1


def test_only_evaluating_submissions_without_proposal_are_picked(factory, tmp_path, service):
    add_submissions(factory, tmp_path, 1, status=SubmissionStatus.RETURNED)
    add_submissions(factory, tmp_path, 1, status=SubmissionStatus.SUPERSEDED)
    with session_scope(factory) as s:
        assert pending_submission_ids(s) == []
    assert evaluate_pending(factory, service).evaluated == 0


def test_second_run_does_nothing(factory, tmp_path, service):
    add_submissions(factory, tmp_path, 2)
    evaluate_pending(factory, service)

    report = evaluate_pending(factory, service)

    assert report.evaluated == 0
    assert service.llm.calls == 2


def test_limit(factory, tmp_path, service):
    add_submissions(factory, tmp_path, 3)
    assert evaluate_pending(factory, service, limit=2).evaluated == 2
    assert evaluate_pending(factory, service).evaluated == 1


def test_one_failure_does_not_stop_the_others(factory, tmp_path):
    ids = add_submissions(factory, tmp_path, 3)
    evaluator = BrokenEvaluator(fail_ids={ids[1]})

    report = evaluate_pending(factory, evaluator)

    assert evaluator.seen == ids
    assert report.evaluated == 2 and report.failed == 1
    result = statuses(factory)
    assert result[ids[0]] is SubmissionStatus.READY_FOR_REVIEW
    # The failed one was rolled back and is still waiting
    assert result[ids[1]] is SubmissionStatus.EVALUATING


def test_repeated_failures_go_to_manual_review(factory, tmp_path):
    [sub_id] = add_submissions(factory, tmp_path, 1)
    evaluator = BrokenEvaluator()

    for run in range(MAX_FAILURES):
        report = evaluate_pending(factory, evaluator)
        assert report.failed == 1
        expected = SubmissionStatus.NEEDS_MANUAL_REVIEW if run == MAX_FAILURES - 1 \
            else SubmissionStatus.EVALUATING
        assert statuses(factory)[sub_id] is expected

    assert report.sent_to_manual_review == 1
    with session_scope(factory) as s:
        proposal = s.get(Submission, sub_id).proposals[0]
        assert not proposal.is_valid
        assert "ConnectionError" in proposal.manual_reason
        actions = [a.action for a in s.scalars(select(AuditEntry))]
        assert actions.count("evaluation_failed") == MAX_FAILURES

    # Not retried any more
    assert evaluate_pending(factory, evaluator).failed == 0


class OutageLLM(FakeLLM):
    """Answers like FakeLLM, but is unreachable while `down` is True."""

    def __init__(self, up_for=0):
        super().__init__()
        self.up_for, self.down, self.attempts = up_for, True, 0

    def complete(self, prompt):
        self.attempts += 1
        if self.down and self.attempts > self.up_for:
            raise LLMUnavailable("Gemini is unreachable: [Errno -3] name resolution")
        return super().complete(prompt)


def outage_service(llm):
    return EvaluationService(
        llm=llm, runner=FakeRunner(), retry=RetryPolicy(3, 0), sleep=lambda s: None
    )


def test_connection_lost_mid_run_postpones_the_rest(factory, tmp_path):
    ids = add_submissions(factory, tmp_path, 4)
    llm = OutageLLM(up_for=1)  # the connection drops after the first answer

    report = evaluate_pending(factory, outage_service(llm))

    assert report.evaluated == 1 and report.failed == 0
    assert report.postponed == 3 and report.sent_to_manual_review == 0
    assert llm.attempts == 2  # stopped at the first failure, did not try the others
    result = statuses(factory)
    assert result[ids[0]] is SubmissionStatus.READY_FOR_REVIEW
    assert all(result[i] is SubmissionStatus.EVALUATING for i in ids[1:])
    with session_scope(factory) as s:
        assert pending_submission_ids(s) == ids[1:]
        assert s.scalars(select(AuditEntry).where(AuditEntry.action == "evaluation_failed")
                         ).all() == []

    llm.down = False  # connection is back: the next run evaluates the rest
    report = evaluate_pending(factory, outage_service(llm))
    assert report.evaluated == 3 and report.postponed == 0
    assert set(statuses(factory).values()) == {SubmissionStatus.READY_FOR_REVIEW}


def test_long_outage_never_sends_to_manual_review(factory, tmp_path):
    [sub_id] = add_submissions(factory, tmp_path, 1)
    llm = OutageLLM()

    for _ in range(MAX_FAILURES + 2):
        report = evaluate_pending(factory, outage_service(llm))
        assert report.postponed == 1 and report.failed == 0

    assert statuses(factory)[sub_id] is SubmissionStatus.EVALUATING
    llm.down = False
    assert evaluate_pending(factory, outage_service(llm)).evaluated == 1
    assert statuses(factory)[sub_id] is SubmissionStatus.READY_FOR_REVIEW


def make_settings(key):
    return Settings(
        google_client_secret_file="x",
        public_base_url="http://localhost:8501",
        database_url="sqlite://",
        llm_api_key=key,
        sync_interval_minutes=10,
    )


def test_no_api_key_means_no_evaluator(factory, tmp_path):
    assert build_evaluator(make_settings("")) is None

    add_submissions(factory, tmp_path, 1)
    job = make_evaluation_job(factory, None)

    assert job() is None
    assert set(statuses(factory).values()) == {SubmissionStatus.EVALUATING}


def test_job_runs_the_queue(factory, tmp_path, service):
    add_submissions(factory, tmp_path, 2)
    assert make_evaluation_job(factory, service)().evaluated == 2
