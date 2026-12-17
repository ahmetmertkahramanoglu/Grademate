"""Step 19 (Ahmet's part): evaluate submissions that the sync has collected.

The sync (SyncScheduler) stores each new submission with status EVALUATING.
evaluate_pending() finds those that have no proposal yet and runs the evaluation
pipeline on them one at a time, each in its own database session:

- one failing submission does not stop the others;
- a submission is found by its status, not by "what the last sync returned", so
  anything left over after a crash or restart is picked up on the next run;
- a submission that keeps failing (e.g. Docker is not running) is retried on the
  next runs and sent to manual review after MAX_FAILURES failures;
- if the AI service cannot be reached (network down, overloaded, quota used up), the
  run stops and every remaining submission waits for the next run. Such outages are
  not counted as failures, so they never send a submission to manual review.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from grademate.db import session_scope
from grademate.models.domain import (
    AuditEntry,
    Proposal,
    Submission,
    SubmissionStatus,
)
from grademate.services.llm import LLMUnavailable

logger = logging.getLogger(__name__)

MAX_FAILURES = 3
FAILED_ACTION = "evaluation_failed"


class Evaluator:
    """What evaluate_pending needs from EvaluationService (tests pass a fake)."""

    def evaluate(self, session: Session, submission: Submission) -> Proposal: ...


@dataclass
class QueueReport:
    evaluated: int = 0
    failed: int = 0
    sent_to_manual_review: int = 0
    postponed: int = 0  # left for the next run because the AI service was unreachable


def pending_submission_ids(session: Session, limit: int | None = None) -> list[int]:
    """Submissions waiting for evaluation, oldest first."""
    query = (
        select(Submission.id)
        .where(Submission.status == SubmissionStatus.EVALUATING)
        .where(~Submission.proposals.any())
        .order_by(Submission.id)
    )
    if limit is not None:
        query = query.limit(limit)
    return list(session.scalars(query))


def _failure_count(session: Session, submission_id: int) -> int:
    return session.scalar(
        select(func.count(AuditEntry.id)).where(
            AuditEntry.submission_id == submission_id,
            AuditEntry.action == FAILED_ACTION,
        )
    )


def _record_failure(
    factory: sessionmaker[Session], submission_id: int, error: Exception
) -> bool:
    """Log the failure; return True if the submission was sent to manual review."""
    with session_scope(factory) as session:
        session.add(
            AuditEntry(
                submission_id=submission_id,
                action=FAILED_ACTION,
                details={"error": type(error).__name__},
            )
        )
        session.flush()
        if _failure_count(session, submission_id) < MAX_FAILURES:
            return False

        submission = session.get(Submission, submission_id)
        submission.proposals.append(
            Proposal(
                is_valid=False,
                manual_reason=(
                    f"automatic evaluation failed {MAX_FAILURES} times "
                    f"(last error: {type(error).__name__})"
                ),
            )
        )
        submission.status = SubmissionStatus.NEEDS_MANUAL_REVIEW
        return True


def evaluate_pending(
    factory: sessionmaker[Session],
    evaluator: Evaluator,
    limit: int | None = None,
) -> QueueReport:
    """Evaluate every pending submission, one at a time. Never raises."""
    report = QueueReport()
    with session_scope(factory) as session:
        ids = pending_submission_ids(session, limit)

    if ids:
        logger.info("Evaluating %s pending submissions.", len(ids))

    for position, submission_id in enumerate(ids):
        try:
            with session_scope(factory) as session:
                submission = session.get(Submission, submission_id)
                # Skip if something else handled it since we listed it
                if submission is None or submission.status is not SubmissionStatus.EVALUATING:
                    continue
                evaluator.evaluate(session, submission)
            report.evaluated += 1
        except LLMUnavailable as error:  # rolled back: still EVALUATING, no proposal
            report.postponed = len(ids) - position
            logger.warning(
                "AI service unreachable (%s); %s submissions left for the next run.",
                type(error).__name__,
                report.postponed,
            )
            break
        except Exception as error:  # the session above was rolled back
            report.failed += 1
            logger.error(
                "Evaluation failed for submission %s: %s.",
                submission_id,
                type(error).__name__,
            )
            try:
                if _record_failure(factory, submission_id, error):
                    report.sent_to_manual_review += 1
            except Exception:
                logger.exception("Could not record the failure of submission %s.", submission_id)

    if ids:
        logger.info(
            "Evaluation finished: %s evaluated, %s failed, %s sent to manual review, "
            "%s postponed.",
            report.evaluated,
            report.failed,
            report.sent_to_manual_review,
            report.postponed,
        )
    return report


def build_evaluator(settings=None) -> Evaluator | None:
    """The real EvaluationService (Gemini + Docker), or None if no LLM key is set."""
    from grademate.config import load_settings
    from grademate.services.evaluation import EvaluationService
    from grademate.services.llm import GeminiClient

    settings = settings or load_settings()
    if not settings.llm_api_key:
        logger.warning("LLM_API_KEY is not set: new submissions will not be evaluated.")
        return None
    return EvaluationService(llm=GeminiClient(settings.llm_api_key, settings.llm_model))


def make_evaluation_job(
    factory: sessionmaker[Session], evaluator: Evaluator | None
) -> Callable[[], QueueReport | None]:
    """A no-argument function the scheduler can call after each sync."""

    def job() -> QueueReport | None:
        if evaluator is None:
            return None
        return evaluate_pending(factory, evaluator)

    return job
