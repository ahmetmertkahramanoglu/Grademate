"""Tests for the background submission synchronization scheduler."""

from unittest.mock import Mock, patch

import pytest

from grademate.db import init_db, make_engine, make_session_factory
from grademate.models.domain import Assignment, AssignmentStatus, Course, Role, User
from grademate.services.sync_scheduler import SyncScheduler

MODULE = "grademate.services.sync_scheduler"


@pytest.fixture
def factory():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)

    yield make_session_factory(engine)

    engine.dispose()


@pytest.fixture
def assignments(factory):
    with factory() as session:
        instructor = User(
            google_id="teacher-1",
            email="teacher@example.com",
            display_name="Test Teacher",
            role=Role.INSTRUCTOR,
        )

        course = Course(
            classroom_course_id="course-1",
            name="Programming 101",
            instructors=[instructor],
        )

        published = Assignment(
            course=course,
            title="Published Assignment",
            max_points=100,
            classroom_coursework_id="assignment-1",
            status=AssignmentStatus.PUBLISHED,
        )

        second = Assignment(
            course=course,
            title="Second Published Assignment",
            max_points=100,
            classroom_coursework_id="assignment-2",
            status=AssignmentStatus.PUBLISHED,
        )

        draft = Assignment(
            course=course,
            title="Draft Assignment",
            max_points=100,
            status=AssignmentStatus.DRAFT,
        )

        missing_id = Assignment(
            course=course,
            title="Missing Classroom ID",
            max_points=100,
            status=AssignmentStatus.PUBLISHED,
        )

        session.add_all(
            [
                instructor,
                course,
                published,
                second,
                draft,
                missing_id,
            ]
        )

        session.commit()

        return {
            "instructor_id": instructor.id,
            "published_id": published.id,
            "second_id": second.id,
            "draft_id": draft.id,
            "missing_id": missing_id.id,
        }


def test_scheduler_default_interval(factory):
    with patch(f"{MODULE}.load_settings") as settings:
        settings.return_value.sync_interval_minutes = 10

        scheduler = SyncScheduler(factory)

    assert scheduler.interval_minutes == 10


def test_scheduler_custom_interval(factory):
    scheduler = SyncScheduler(factory, interval_minutes=5)

    assert scheduler.interval_minutes == 5


def test_scheduler_rejects_invalid_interval(factory):
    with pytest.raises(ValueError, match="positive"):
        SyncScheduler(factory, interval_minutes=0)


def test_scheduler_finds_published_assignments(
    factory,
    assignments,
):
    scheduler = SyncScheduler(factory)

    targets = dict(scheduler._get_published_assignments())

    assert len(targets) == 2

    assert targets[assignments["published_id"]] == [assignments["instructor_id"]]

    assert targets[assignments["second_id"]] == [assignments["instructor_id"]]

    assert assignments["draft_id"] not in targets
    assert assignments["missing_id"] not in targets


def test_scheduler_selects_available_instructor(factory):
    scheduler = SyncScheduler(factory)

    with patch(f"{MODULE}.load_credentials") as credentials:
        credentials.side_effect = [
            None,
            Mock(valid=False, refresh_token=None),
            Mock(valid=True),
        ]

        selected = scheduler._select_instructor([1, 2, 3])

    assert selected == 3


def test_scheduler_selects_refreshable_credentials(factory):
    scheduler = SyncScheduler(factory)

    with patch(f"{MODULE}.load_credentials") as credentials:
        credentials.return_value = Mock(
            valid=False,
            refresh_token="test-refresh-token",
        )

        selected = scheduler._select_instructor([1])

    assert selected == 1


def test_scheduler_sync_all(factory, assignments):
    scheduler = SyncScheduler(factory)

    with (
        patch(f"{MODULE}.load_credentials") as credentials,
        patch(f"{MODULE}.SubmissionCollector") as collector,
    ):
        credentials.return_value = Mock(valid=True)

        collector.return_value.collect.return_value = [
            Mock(),
            Mock(),
        ]

        total = scheduler.sync_all()

    assert total == 4
    assert collector.return_value.collect.call_count == 2

    collector.return_value.collect.assert_any_call(
        assignment_id=assignments["published_id"],
        user_id=assignments["instructor_id"],
    )

    collector.return_value.collect.assert_any_call(
        assignment_id=assignments["second_id"],
        user_id=assignments["instructor_id"],
    )


def test_scheduler_skips_missing_credentials(
    factory,
    assignments,
):
    scheduler = SyncScheduler(factory)

    with (
        patch(f"{MODULE}.load_credentials") as credentials,
        patch(f"{MODULE}.SubmissionCollector") as collector,
    ):
        credentials.return_value = None

        total = scheduler.sync_all()

    assert total == 0

    collector.assert_not_called()


def test_scheduler_continues_after_assignment_failure(
    factory,
    assignments,
):
    scheduler = SyncScheduler(factory)

    with (
        patch(f"{MODULE}.load_credentials") as credentials,
        patch(f"{MODULE}.SubmissionCollector") as collector,
    ):
        credentials.return_value = Mock(valid=True)

        collector.return_value.collect.side_effect = [
            RuntimeError("Synchronization failed"),
            [Mock()],
        ]

        total = scheduler.sync_all()

    assert total == 1
    assert collector.return_value.collect.call_count == 2


def test_scheduler_prevents_overlapping_sync(factory):
    scheduler = SyncScheduler(factory)

    scheduler._lock.acquire()

    try:
        with patch.object(scheduler, "_sync_all") as sync:
            total = scheduler.sync_all()

            assert total == 0

            sync.assert_not_called()

    finally:
        scheduler._lock.release()


def test_scheduler_start(factory):
    scheduler = SyncScheduler(
        factory,
        interval_minutes=10,
    )

    scheduler.scheduler = Mock(running=False)

    scheduler.start()

    scheduler.scheduler.add_job.assert_called_once_with(
        scheduler.sync_all,
        trigger="interval",
        minutes=10,
        id="submission_sync",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    scheduler.scheduler.start.assert_called_once()


def test_scheduler_does_not_start_twice(factory):
    scheduler = SyncScheduler(factory)

    scheduler.scheduler = Mock(running=True)

    scheduler.start()

    scheduler.scheduler.add_job.assert_not_called()
    scheduler.scheduler.start.assert_not_called()


def test_scheduler_stop(factory):
    scheduler = SyncScheduler(factory)

    scheduler.scheduler = Mock(running=True)

    scheduler.stop()

    scheduler.scheduler.shutdown.assert_called_once_with(wait=True)


def test_scheduler_stop_when_not_running(factory):
    scheduler = SyncScheduler(factory)

    scheduler.scheduler = Mock(running=False)

    scheduler.stop()

    scheduler.scheduler.shutdown.assert_not_called()
