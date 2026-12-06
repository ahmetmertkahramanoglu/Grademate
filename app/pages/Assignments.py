"""Assignment creation form."""

import sys
from datetime import datetime, time
from pathlib import Path

import streamlit as st

from grademate.config import load_settings

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from grademate.db import (  # noqa: E402
    init_db,
    make_engine,
    make_session_factory,
    session_scope,
)
from grademate.models.domain import (  # noqa: E402
    Assignment,
    Course,
    RubricCriterion,
    TestCase,
)

DATABASE_URL = load_settings().database_url


@st.cache_resource
def get_factory():
    engine = make_engine(DATABASE_URL)
    init_db(engine)
    return make_session_factory(engine)


st.title("Assignments")
st.write("Create a new assignment with rubric and test cases.")

factory = get_factory()

with session_scope(factory) as session:
    courses = session.query(Course).all()
    course_names = [c.name for c in courses]

if not courses:
    st.warning("No course yet. Create a demo course first.")
    if st.button("Create demo course"):
        with session_scope(factory) as session:
            course = Course(
                classroom_course_id="demo-course",
                name="Programming 101",
            )
            session.add(course)
        st.rerun()
    st.stop()

course_name = st.selectbox("Course", course_names)

# Ahmet follow-up: count inputs above the form, so changing them updates rows immediately
criterion_count = st.number_input("How many criteria?", min_value=1, max_value=10, value=2)
test_count = st.number_input("How many test cases?", min_value=1, max_value=10, value=1)

with st.form("assignment_form"):
    title = st.text_input("Title")
    description = st.text_area("Description")
    due_date = st.date_input("Due date")
    due_time = st.time_input("Due time", value=time(23, 59))
    max_points = st.number_input("Max points", min_value=1, value=100)

    st.subheader("Rubric criteria")
    criteria_inputs = []
    for i in range(int(criterion_count)):
        col_a, col_b = st.columns([3, 1])
        with col_a:
            name = st.text_input(f"Criterion {i + 1} name", value=f"Criterion {i + 1}")
        with col_b:
            points = st.number_input(
                f"Criterion {i + 1} points",
                min_value=0,
                value=0,
                key=f"criterion_points_{i}",
            )
        criteria_inputs.append((name, points))

    st.subheader("Test cases")
    test_inputs = []
    for i in range(int(test_count)):
        test_input = st.text_area(f"Test {i + 1} input", key=f"test_input_{i}")
        expected = st.text_area(
            f"Test {i + 1} expected output",
            key=f"test_expected_{i}",
        )
        test_inputs.append((test_input, expected))

    submitted = st.form_submit_button("Save assignment")

if submitted:
    # Ahmet follow-up: expected output cannot be empty
    for _, expected in test_inputs:
        if not expected.strip():
            st.error("Expected output cannot be empty.")
            st.stop()
    if not title.strip():
        st.error("Title cannot be empty.")
        st.stop()
    total = sum(points for _, points in criteria_inputs)
    if total != max_points:
        st.error(f"Rubric total is {total}, but max points is {max_points}. They must be equal.")
        st.stop()

    due_at = datetime.combine(due_date, due_time)
    with session_scope(factory) as session:
        course = session.query(Course).filter_by(name=course_name).one()
        assignment = Assignment(
            course_id=course.id,
            title=title.strip(),
            description=description,
            due_at=due_at,
            max_points=int(max_points),
        )
        for name, points in criteria_inputs:
            assignment.criteria.append(
                RubricCriterion(
                    name=name,
                    max_points=int(points),
                    position=len(assignment.criteria),
                )
            )
        for test_input, expected in test_inputs:
            assignment.test_cases.append(
                TestCase(
                    input=test_input,
                    expected_output=expected,
                )
            )
        session.add(assignment)

    st.success(f"Assignment '{title}' saved!")
    st.balloons()
