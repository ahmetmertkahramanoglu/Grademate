"""Assignment creation form."""

from datetime import datetime, time

import streamlit as st
from auth_helper import get_factory, require_role, show_class_role
from googleapiclient.errors import HttpError

from grademate.db import session_scope
from grademate.models.domain import (
    Assignment,
    AssignmentStatus,
    Course,
    Role,
    RubricCriterion,
    SubmissionStatus,
    TestCase,
    User,
)
from grademate.services.assignment_service import AssignmentService

user = require_role(Role.INSTRUCTOR)

st.title("Assignments")
st.write("Create a new assignment with rubric and test cases.")

factory = get_factory()

with session_scope(factory) as session:
    courses = (
        session.query(Course)
        .filter(Course.instructors.any(User.id == user["id"]))
        .order_by(Course.name)
        .all()
    )

    course_options = {
        course.id: (
            f"{course.name} ({course.section})"
            if course.section
            else course.name
        )
        for course in courses
    }

if not course_options:
    st.warning("No course available for your account.")

    if st.button("Create demo course"):
        with session_scope(factory) as session:
            instructor = session.get(User, user["id"])

            demo_course_id = f"demo-course-{user['id']}"

            course = (
                session.query(Course)
                .filter_by(classroom_course_id=demo_course_id)
                .one_or_none()
            )

            if course is None:
                course = Course(
                    classroom_course_id=demo_course_id,
                    name="Programming 101",
                    section="Demo",
                )
                course.instructors.append(instructor)
                session.add(course)

            elif instructor not in course.instructors:
                st.error("You do not have access to this course.")
                st.stop()

        st.rerun()

    st.stop()

course_id = st.selectbox(
    "Course",
    options=list(course_options),
    format_func=lambda course_id: course_options[course_id],
)
show_class_role(user, course_options[course_id], Role.INSTRUCTOR)

# --- Step 12: Assignment list ---
st.subheader("Assignments")

with session_scope(factory) as session:
    assignments = (
        session.query(Assignment)
        .join(Assignment.course)
        .filter(
            Assignment.course_id == course_id,
            Course.instructors.any(User.id == user["id"]),
        )
        .order_by(Assignment.id.desc())
        .all()
    )

    assignment_rows = []
    for a in assignments:
        # SUPERSEDED olan eski teslimleri sayma
        current_count = sum(
            1 for s in a.submissions
            if s.status != SubmissionStatus.SUPERSEDED
        )
        assignment_rows.append({
            "ID": a.id,
            "Title": a.title,
            "Status": a.status.value,
            "Submissions": current_count,
        })

if not assignment_rows:
    st.info("No assignments yet for this course.")
else:
    st.dataframe(assignment_rows, use_container_width=True)

    selected_list_id = st.selectbox(
        "Select an assignment to see submissions",
        options=[r["ID"] for r in assignment_rows],
        format_func=lambda aid: next(
            r["Title"] for r in assignment_rows if r["ID"] == aid
        ),
        key="list_assignment_id",
    )

    # Build the rows inside the session: student names are loaded lazily
    with session_scope(factory) as session:
        selected = session.get(Assignment, selected_list_id)
        sub_rows = [
            {
                "Student": s.student.display_name,
                "Status": s.status.value,
                "Turned in": str(s.turned_in_at) if s.turned_in_at else "-",
                "Late": "Yes" if s.is_late else "No",
            }
            for s in selected.submissions
            if s.status != SubmissionStatus.SUPERSEDED
        ]

    if not sub_rows:
        st.info("No submissions yet for this assignment.")
    else:
        st.dataframe(sub_rows, use_container_width=True)

# Count inputs sit above the form so changing them updates the rows immediately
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
            name = st.text_input(
                f"Criterion {i + 1} name",
                value=f"Criterion {i + 1}",
            )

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
        test_input = st.text_area(
            f"Test {i + 1} input",
            key=f"test_input_{i}",
        )

        expected = st.text_area(
            f"Test {i + 1} expected output",
            key=f"test_expected_{i}",
        )

        test_inputs.append((test_input, expected))

    submitted = st.form_submit_button("Save assignment")

if submitted:
    for _, expected in test_inputs:
        if not expected.strip():
            st.error("Expected output cannot be empty.")
            st.stop()

    if not title.strip():
        st.error("Title cannot be empty.")
        st.stop()

    total = sum(points for _, points in criteria_inputs)

    if total != max_points:
        st.error(
            f"Rubric total is {total}, but max points is "
            f"{max_points}. They must be equal."
        )
        st.stop()

    due_at = datetime.combine(due_date, due_time)

    with session_scope(factory) as session:
        course = (
            session.query(Course)
            .filter(
                Course.id == course_id,
                Course.instructors.any(User.id == user["id"]),
            )
            .one_or_none()
        )

        if course is None:
            st.error("You do not have access to this course.")
            st.stop()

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
    st.rerun()


st.divider()
st.subheader("Publish assignment")

if message := st.session_state.pop("assignment_publish_success", None):
    st.success(message)

with session_scope(factory) as session:
    drafts = (
        session.query(Assignment)
        .join(Assignment.course)
        .filter(
            Assignment.course_id == course_id,
            Assignment.status == AssignmentStatus.DRAFT,
            Assignment.classroom_coursework_id.is_(None),
            Course.instructors.any(User.id == user["id"]),
            ~Course.classroom_course_id.startswith("demo-course"),
        )
        .order_by(Assignment.id.desc())
        .all()
    )

    draft_options = {
        draft.id: f"{draft.title} (ID: {draft.id})"
        for draft in drafts
    }

if not draft_options:
    st.info("No draft assignments available for publishing.")

else:
    selected_assignment_id = st.selectbox(
        "Select a draft assignment",
        options=list(draft_options),
        format_func=lambda assignment_id: draft_options[assignment_id],
        key="publish_assignment_id",
    )

    st.caption("Assignment due times are interpreted as UTC+3.")

    if st.button("Publish to Google Classroom", type="primary"):
        try:
            with st.spinner("Publishing assignment..."):
                with session_scope(factory) as session:
                    service = AssignmentService(session)

                    published = service.publish(
                        assignment_id=selected_assignment_id,
                        user_id=user["id"],
                    )

                    published_title = published.title

        except (ValueError, PermissionError) as exc:
            st.error(str(exc))

        except HttpError:
            st.error(
                "Google Classroom rejected the request. "
                "Check Classroom before trying again."
            )

        except Exception:
            st.error(
                "Publishing could not be confirmed. "
                "Check Google Classroom before retrying."
            )

        else:
            st.session_state["assignment_publish_success"] = (
                f"Assignment '{published_title}' published successfully!"
            )
            st.rerun()
