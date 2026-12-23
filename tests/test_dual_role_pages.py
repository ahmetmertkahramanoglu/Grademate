"""A user who teaches one course and is a student in another can use both sides."""

from pathlib import Path
from unittest.mock import patch

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from grademate.db import init_db, make_engine, make_session_factory, session_scope
from grademate.models.domain import (
    Approval,
    Assignment,
    AssignmentStatus,
    Course,
    Role,
    Submission,
    SubmissionStatus,
    User,
)

APP = Path(__file__).resolve().parents[1] / "app"
TEACHES = [{"classroom_course_id": "c-own", "name": "Club Course", "section": ""}]
STUDIES = [{"classroom_course_id": "c-1", "name": "GradeMate Test Course", "section": "Team 5"}]


@pytest.fixture
def ids(tmp_path, monkeypatch):
    """Zeynep (instructor elsewhere) and Ahmet each have a returned grade in Sude's course."""
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.syspath_prepend(str(APP))
    st.cache_resource.clear()

    engine = make_engine(url)
    init_db(engine)
    with session_scope(make_session_factory(engine)) as s:
        sude, zeynep, ahmet, newcomer = (
            User(google_id=n, email=f"{n}@example.com", display_name=n, role=role)
            for n, role in [
                ("sude", Role.INSTRUCTOR),
                ("zeynep", Role.INSTRUCTOR),
                ("ahmet", Role.STUDENT),
                ("newcomer", Role.INSTRUCTOR),
            ]
        )
        course = Course(classroom_course_id="c-1", name="GradeMate Test Course", section="")
        course.instructors.append(sude)
        assignment = Assignment(
            course=course, title="Sum", max_points=100, status=AssignmentStatus.PUBLISHED
        )
        s.add_all([sude, zeynep, ahmet, newcomer, assignment])
        s.flush()
        for student, total in [(zeynep, 71), (ahmet, 93)]:
            submission = Submission(
                assignment=assignment,
                student_id=student.id,
                classroom_submission_id=f"sub-{student.google_id}",
                anon_id=f"anon-{student.google_id}",
                status=SubmissionStatus.RETURNED,
            )
            submission.approval = Approval(
                approved_by_id=sude.id,
                final_total=total,
                final_feedback=f"Feedback for {student.google_id}",
            )
            s.add(submission)
        result = {u.google_id: u.id for u in (sude, zeynep, ahmet, newcomer)}
    engine.dispose()
    yield result
    st.cache_resource.clear()


def open_page(name, user_id=None):
    page = AppTest.from_file(str(APP / name), default_timeout=30)
    if user_id is not None:
        page.session_state["user_id"] = user_id
    return page.run()


def text_of(page):
    return "\n".join(str(e.value) for kind in ("markdown", "subheader", "info", "error", "warning")
                     for e in page.get(kind))


def test_instructor_who_is_also_a_student_sees_only_their_own_feedback(ids):
    page = open_page("pages/Feedback.py", ids["zeynep"])

    assert not page.exception and not page.error
    assert "Feedback for zeynep" in text_of(page)
    assert "Feedback for ahmet" not in text_of(page)
    assert len(page.selectbox[0].options) == 1


def test_student_still_sees_only_their_own_feedback(ids):
    page = open_page("pages/Feedback.py", ids["ahmet"])

    assert not page.exception
    assert "Feedback for ahmet" in text_of(page)
    assert "Feedback for zeynep" not in text_of(page)


def test_instructor_does_not_see_their_students_grades_on_feedback(ids):
    page = open_page("pages/Feedback.py", ids["sude"])

    assert not page.exception
    assert "No returned assignments yet" in text_of(page)
    assert "Feedback for" not in text_of(page)


def test_feedback_still_requires_sign_in(ids):
    # AppTest has no browser: its cookies object is a mock, so use an empty jar instead
    with patch.object(type(st.context), "cookies", {}):
        page = open_page("pages/Feedback.py")

    assert not page.exception
    assert "Please sign in with Google first." in text_of(page)
    assert not page.selectbox


@pytest.mark.parametrize("name", ["Assignments", "Review", "Report"])
def test_students_still_cannot_open_instructor_pages(ids, name):
    page = open_page(f"pages/{name}.py", ids["ahmet"])

    assert "You do not have permission to access this page." in text_of(page)


def open_home(user_id, student_courses):
    with (
        patch("scheduler_helper.get_sync_scheduler"),
        patch("grademate.services.course_service.fetch_instructor_courses", return_value=TEACHES),
        patch(
            "grademate.services.course_service.fetch_student_courses",
            return_value=student_courses,
        ),
    ):
        return open_page("Home.py", user_id)


def test_home_shows_the_role_of_the_selected_class(ids):
    with (
        patch("scheduler_helper.get_sync_scheduler"),
        patch("grademate.services.course_service.fetch_instructor_courses", return_value=TEACHES),
        patch("grademate.services.course_service.fetch_student_courses", return_value=STUDIES),
    ):
        page = open_page("Home.py", ids["zeynep"])
        assert not page.exception
        assert "Role: Instructor" in text_of(page)
        assert "Role: Student" not in text_of(page)

        page.sidebar.selectbox(key="home_class").select("c-1").run()

    assert not page.exception
    assert "Role: Student" in text_of(page)
    assert "Role: Instructor" not in text_of(page)


def test_feedback_shows_the_student_role(ids):
    page = open_page("pages/Feedback.py", ids["zeynep"])

    assert "Role: Student" in text_of(page)


@pytest.mark.parametrize("name", ["Assignments", "Review", "Report"])
def test_instructor_pages_show_the_instructor_role(ids, name):
    page = open_page(f"pages/{name}.py", ids["sude"])

    assert not page.exception
    assert "Role: Instructor" in text_of(page)


def test_home_of_a_plain_instructor_is_unchanged(ids):
    page = open_home(ids["newcomer"], [])

    assert not page.exception
    assert "Role: Instructor" in text_of(page)
    assert "Instructor and Student" not in text_of(page)
    assert "Courses you are a student in" not in text_of(page)
