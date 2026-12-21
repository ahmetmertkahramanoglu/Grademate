"""Background scheduler for Google Classroom submission synchronization."""

import logging
from collections.abc import Callable
from threading import Lock

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from grademate.config import load_settings
from grademate.db import session_scope
from grademate.models.domain import Assignment, AssignmentStatus, Role
from grademate.services.submission_collector import SubmissionCollector
from grademate.services.token_storage import load_credentials

logger = logging.getLogger(__name__)


class SyncScheduler:
    """Periodically collect submissions for published assignments."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        interval_minutes: int | None = None,
        after_sync: Callable[[], object] | None = None,
    ):
        self.factory = factory
        self.after_sync = after_sync

        self.interval_minutes = (
            interval_minutes
            if interval_minutes is not None
            else load_settings().sync_interval_minutes
        )

        if self.interval_minutes <= 0:
            raise ValueError("Sync interval must be positive.")

        self.scheduler = BackgroundScheduler(timezone="UTC")
        self._lock = Lock()

    def _get_published_assignments(self) -> list[tuple[int, list[int]]]:
        """Find published assignments and their eligible instructors."""
        targets = []

        with session_scope(self.factory) as session:
            assignments = session.scalars(
                select(Assignment).where(
                    Assignment.status == AssignmentStatus.PUBLISHED,
                    Assignment.classroom_coursework_id.is_not(None),
                )
            ).all()

            for assignment in assignments:
                instructor_ids = sorted(
                    instructor.id
                    for instructor in assignment.course.instructors
                    if instructor.role is Role.INSTRUCTOR
                )

                if instructor_ids:
                    targets.append((assignment.id, instructor_ids))

        return targets

    def _select_instructor(
        self,
        instructor_ids: list[int],
    ) -> int | None:
        """Select an instructor with stored Google credentials."""
        for instructor_id in instructor_ids:
            credentials = load_credentials(instructor_id)

            if credentials is None:
                continue

            if credentials.valid or credentials.refresh_token:
                return instructor_id

        return None

    def sync_all(self) -> int:
        """Synchronize published assignments and return new submission count."""
        if not self._lock.acquire(blocking=False):
            logger.info("Submission synchronization is already running.")
            return 0

        try:
            return self._sync_all()
        finally:
            self._lock.release()

    def _sync_all(self) -> int:
        """Run one synchronization cycle and its optional post-sync job."""
        total_collected = 0
        failed_assignments = 0
        skipped_assignments = 0

        logger.info("Submission synchronization started.")

        targets = self._get_published_assignments()

        logger.info(
            "Found %s published assignments to synchronize.",
            len(targets),
        )

        for assignment_id, instructor_ids in targets:
            try:
                instructor_id = self._select_instructor(instructor_ids)

                if instructor_id is None:
                    skipped_assignments += 1

                    logger.warning(
                        "No available instructor credentials for assignment %s.",
                        assignment_id,
                    )
                    continue

                with session_scope(self.factory) as session:
                    collector = SubmissionCollector(session)

                    collected = collector.collect(
                        assignment_id=assignment_id,
                        user_id=instructor_id,
                    )

                    collected_count = len(collected)

                total_collected += collected_count

                logger.info(
                    "Assignment %s synchronized: %s new submissions.",
                    assignment_id,
                    collected_count,
                )

            except Exception as exc:
                failed_assignments += 1

                logger.error(
                    "Synchronization failed for assignment %s: %s.",
                    assignment_id,
                    type(exc).__name__,
                )

        logger.info(
            "Synchronization completed: %s new submissions, "
            "%s failed assignments, %s skipped assignments.",
            total_collected,
            failed_assignments,
            skipped_assignments,
        )

        if self.after_sync is not None:
            try:
                self.after_sync()
            except Exception as exc:
                logger.error(
                    "Post-sync evaluation failed: %s.",
                    type(exc).__name__,
                )

        return total_collected

    def start(self) -> None:
        """Start periodic synchronization."""
        if self.scheduler.running:
            return

        self.scheduler.add_job(
            self.sync_all,
            trigger="interval",
            minutes=self.interval_minutes,
            id="submission_sync",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )

        self.scheduler.start()

        logger.info(
            "Submission scheduler started with a %s-minute interval.",
            self.interval_minutes,
        )

    def stop(self) -> None:
        """Stop periodic synchronization."""
        if self.scheduler.running:
            self.scheduler.shutdown(wait=True)

            logger.info("Submission scheduler stopped.")
