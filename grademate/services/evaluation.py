"""Step 16 (part 2): the evaluation pipeline (SDD Figure 5 and Figure 12).

empty / non-Python file -> manual review
otherwise: anonymize -> scan for grader instructions -> run tests in Docker
           -> ask the AI (up to 3 attempts) -> validate
valid and no grader instructions -> READY_FOR_REVIEW, else NEEDS_MANUAL_REVIEW (with reason)
AI service unreachable (LLMUnavailable) -> raised, so the caller can try again later
"""

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from grademate.models.domain import (
    Assignment,
    AuditEntry,
    CriterionScore,
    Proposal,
    Submission,
    SubmissionStatus,
    TestCase,
    TestResult,
)
from grademate.services.anonymizer import Anonymizer, roster_for
from grademate.services.injection import InjectionDetector
from grademate.services.llm import LLMClient, LLMError, LLMUnavailable, PromptBuilder, TestSummary
from grademate.services.sandbox import SandboxResult, SandboxRunner
from grademate.services.validator import ProposalDraft, ProposalValidator


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    backoff_s: float = 2.0


@dataclass
class EvaluationOutcome:
    status: SubmissionStatus
    test_runs: list[tuple[TestCase, SandboxResult]] = field(default_factory=list)
    draft: ProposalDraft | None = None
    manual_reason: str | None = None
    injection_hits: list[str] = field(default_factory=list)
    attempts: int = 0


class EvaluationService:
    def __init__(
        self,
        llm: LLMClient,
        runner: SandboxRunner | None = None,
        anonymizer: Anonymizer | None = None,
        detector: InjectionDetector | None = None,
        prompts: PromptBuilder | None = None,
        validator: ProposalValidator | None = None,
        retry: RetryPolicy | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.llm = llm
        self.runner = runner or SandboxRunner()
        self.anonymizer = anonymizer or Anonymizer()
        self.detector = detector or InjectionDetector()
        self.prompts = prompts or PromptBuilder()
        self.validator = validator or ProposalValidator()
        self.retry = retry or RetryPolicy()
        self._sleep = sleep

    # -- pure pipeline: no database ------------------------------------------------

    def evaluate_code(
        self, code: str, assignment: Assignment, roster: Iterable[str] = ()
    ) -> EvaluationOutcome:
        if not code.strip():
            return EvaluationOutcome(
                SubmissionStatus.NEEDS_MANUAL_REVIEW, manual_reason="empty file"
            )

        anonymized = self.anonymizer.anonymize(code, roster)
        hits = self.detector.scan(code)

        runs = [
            (tc, self.runner.run(code, tc.input, tc.expected_output))
            for tc in assignment.test_cases
        ]
        summaries = [
            TestSummary(
                number=i,
                outcome=result.outcome.value,
                hidden=tc.hidden,
                test_input=tc.input,
                expected=tc.expected_output,
                actual=result.stdout,
            )
            for i, (tc, result) in enumerate(runs, start=1)
        ]
        prompt = self.prompts.build(assignment, anonymized, summaries)
        outcomes = [result.outcome for _, result in runs]

        draft: ProposalDraft | None = None
        last_errors: list[str] = []
        attempts = 0
        for attempt in range(1, self.retry.max_attempts + 1):
            attempts = attempt
            try:
                candidate = self.validator.parse(self.llm.complete(prompt))
                check = self.validator.validate(candidate, assignment.criteria, outcomes)
                if check.ok:
                    draft = candidate
                    break
                last_errors = check.errors
            except LLMUnavailable:
                # Not the submission's fault: leave it for a later run (evaluation_queue)
                raise
            except (LLMError, ValueError) as exc:
                last_errors = [str(exc)]
            if attempt < self.retry.max_attempts:
                self._sleep(self.retry.backoff_s)

        outcome = EvaluationOutcome(
            SubmissionStatus.READY_FOR_REVIEW,
            test_runs=runs,
            draft=draft,
            injection_hits=hits,
            attempts=attempts,
        )
        if draft is None:
            outcome.status = SubmissionStatus.NEEDS_MANUAL_REVIEW
            outcome.manual_reason = (
                f"AI answer invalid after {attempts} attempts: " + "; ".join(last_errors)
            )
        elif hits:
            outcome.status = SubmissionStatus.NEEDS_MANUAL_REVIEW
            outcome.manual_reason = "possible grader instructions in code: " + ", ".join(hits)
        return outcome

    # -- database wrapper ----------------------------------------------------------

    def evaluate(self, session: Session, submission: Submission) -> Proposal:
        """Evaluate one stored submission, save the results and return the Proposal."""
        py_files = [f for f in submission.files if f.file_name.lower().endswith(".py")]
        if not py_files:
            outcome = EvaluationOutcome(
                SubmissionStatus.NEEDS_MANUAL_REVIEW,
                manual_reason="no Python (.py) file in the submission",
            )
        else:
            submission.status = SubmissionStatus.EVALUATING
            session.flush()
            code = Path(py_files[0].local_path).read_text(encoding="utf-8", errors="replace")
            student = submission.student
            roster = roster_for(student.display_name, student.email) if student else []
            outcome = self.evaluate_code(code, submission.assignment, roster)

        for tc, result in outcome.test_runs:
            submission.test_results.append(
                TestResult(
                    test_case=tc,
                    outcome=result.outcome,
                    stdout=result.stdout,
                    duration_ms=result.duration_ms,
                )
            )

        proposal = Proposal(
            is_valid=outcome.draft is not None,
            manual_reason=outcome.manual_reason,
        )
        if outcome.draft is not None:
            by_name = {c.name.strip().lower(): c for c in submission.assignment.criteria}
            proposal.total = outcome.draft.total
            proposal.feedback = outcome.draft.feedback
            proposal.error_tags = outcome.draft.error_tags
            proposal.scores = [
                CriterionScore(
                    criterion=by_name[s.criterion.lower()],
                    score=s.score,
                    justification=s.justification,
                )
                for s in outcome.draft.scores
            ]
        submission.proposals.append(proposal)
        submission.status = outcome.status

        session.add(
            AuditEntry(
                submission_id=submission.id,
                action="proposal_created",
                details={
                    "status": outcome.status.value,
                    "attempts": outcome.attempts,
                    "ai_total": proposal.total,
                    "manual_reason": outcome.manual_reason,
                },
            )
        )
        session.flush()
        return proposal
