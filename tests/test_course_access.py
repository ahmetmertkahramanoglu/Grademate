"""Tests for instructor-level course access."""

import pytest

from grademate.db import (
    init_db,
    make_engine,
    make_session_factory,
    session_scope,
)
from grademate.models.domain import Course, Role, User


@pytest.fixture
def factory():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)

    yield make_session_factory(engine)

    engine.dispose()


@pytest.fixture
def course_data(factory):
    with session_scope(factory) as session:
        instructor_a = User(
            google_id="teacher-a",
            email="teacher-a@example.com",
            display_name="Teacher A",
            role=Role.INSTRUCTOR,
        )

        instructor_b = User(
            google_id="teacher-b",
            email="teacher-b@example.com",
            display_name="Teacher B",
            role=Role.INSTRUCTOR,
        )

        course_a = Course(
            classroom_course_id="course-a",
            name="Programming 101",
            instructors=[instructor_a],
        )

        course_b = Course(
            classroom_course_id="course-b",
            name="Programming 101",
            instructors=[instructor_b],
        )

        shared_course = Course(
            classroom_course_id="shared-course",
            name="Data Structures",
            instructors=[instructor_a, instructor_b],
        )

        unassigned_course = Course(
            classroom_course_id="unassigned-course",
            name="Algorithms",
        )

        session.add_all(
            [
                course_a,
                course_b,
                shared_course,
                unassigned_course,
            ]
        )

        session.flush()

        return {
            "instructor_a": instructor_a.id,
            "instructor_b": instructor_b.id,
            "course_a": course_a.id,
            "course_b": course_b.id,
            "shared_course": shared_course.id,
            "unassigned_course": unassigned_course.id,
        }


def test_instructor_lists_only_own_courses(factory, course_data):
    with session_scope(factory) as session:
        courses = (
            session.query(Course)
            .filter(
                Course.instructors.any(
                    User.id == course_data["instructor_a"]
                )
            )
            .all()
        )

        course_ids = {course.id for course in courses}

        assert course_ids == {
            course_data["course_a"],
            course_data["shared_course"],
        }


@pytest.mark.parametrize(
    "instructor_key, course_key, allowed",
    [
        ("instructor_a", "course_a", True),
        ("instructor_a", "course_b", False),
        ("instructor_b", "course_b", True),
        ("instructor_b", "course_a", False),
        ("instructor_a", "shared_course", True),
        ("instructor_b", "shared_course", True),
        ("instructor_a", "unassigned_course", False),
    ],
)
def test_course_access(
    factory,
    course_data,
    instructor_key,
    course_key,
    allowed,
):
    with session_scope(factory) as session:
        course = (
            session.query(Course)
            .filter(
                Course.id == course_data[course_key],
                Course.instructors.any(
                    User.id == course_data[instructor_key]
                ),
            )
            .one_or_none()
        )

        assert (course is not None) == allowed