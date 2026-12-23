"""Class report page: per-assignment averages, top errors, Excel and CSV export."""

import csv
import io
from collections import Counter

import streamlit as st
from auth_helper import get_factory, require_role, show_class_role

from grademate.db import session_scope
from grademate.models.domain import (
    Assignment,
    AuditEntry,
    Course,
    Role,
    Submission,
    SubmissionStatus,
    User,
)
from grademate.services.report_export import build_report_xlsx

user = require_role(Role.INSTRUCTOR)

st.title("Report")
st.write("Class report per assignment: averages, top errors, Excel and CSV export.")

factory = get_factory()

# --- Course + assignment pickers ---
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
    st.stop()

course_id = st.selectbox(
    "Course",
    options=list(course_options),
    format_func=lambda cid: course_options[cid],
    key="report_course_id",
)
show_class_role(user, course_options[course_id], Role.INSTRUCTOR)

with session_scope(factory) as session:
    assignments = (
        session.query(Assignment)
        .filter(
            Assignment.course_id == course_id,
            Assignment.course.has(
                Course.instructors.any(User.id == user["id"])
            ),
        )
        .order_by(Assignment.id.desc())
        .all()
    )
    assignment_options = {
        a.id: f"{a.title} (ID: {a.id})" for a in assignments
    }

if not assignment_options:
    st.info("No assignments yet for this course.")
    st.stop()

assignment_id = st.selectbox(
    "Assignment",
    options=list(assignment_options),
    format_func=lambda aid: assignment_options[aid],
    key="report_assignment_id",
)

# --- Load submissions + scores ---
with session_scope(factory) as session:
    assignment = session.get(Assignment, assignment_id)
    criteria = list(assignment.criteria)

    submissions = (
        session.query(Submission)
        .filter(
            Submission.assignment_id == assignment_id,
            Submission.status != SubmissionStatus.SUPERSEDED,
        )
        .order_by(Submission.id)
        .all()
    )

    rows = []
    all_error_tags = []

    for s in submissions:
        final_scores = {}
        approved_entry = (
            session.query(AuditEntry)
            .filter(
                AuditEntry.submission_id == s.id,
                AuditEntry.action == "approved",
            )
            .order_by(AuditEntry.id.desc())
            .first()
        )
        if approved_entry:
            final_scores = approved_entry.details.get("final_scores", {})

        proposal = s.proposals[-1] if s.proposals else None
        if not final_scores and proposal:
            final_scores = {
                str(score.criterion_id): score.score
                for score in proposal.scores
            }

        error_tags = list(proposal.error_tags) if proposal else []
        all_error_tags.extend(error_tags)

        total = None
        if s.approval:
            total = s.approval.final_total
        elif proposal:
            total = proposal.total

        rows.append(
            {
                "student": s.student.display_name,
                "status": s.status.value,
                "scores": final_scores,
                "total": total,
                "error_tags": error_tags,
            }
        )

if not rows:
    st.info("No submissions yet for this assignment.")
    st.stop()

# --- Averages per criterion ---
st.subheader("Average per criterion")

for criterion in criteria:
    values = []
    for r in rows:
        score = r["scores"].get(str(criterion.id))
        if score is not None:
            values.append(float(score))
    if values:
        avg = sum(values) / len(values)
        st.write(
            f"{criterion.name} (max {criterion.max_points}): "
            f"**{avg:.2f}** from {len(values)} submissions"
        )
    else:
        st.write(f"{criterion.name}: no scores yet")

# --- Top 3 error tags + student groups ---
st.subheader("Top 3 error tags")

counter = Counter(all_error_tags)
top_3 = counter.most_common(3)

if not top_3:
    st.write("No error tags yet.")
else:
    for tag, count in top_3:
        st.write(f"**{tag}** - {count} times")
        students = [
            r["student"] for r in rows if tag in r["error_tags"]
        ]
        st.caption(f"Students with this error: {', '.join(students)}")

# --- Excel + CSV export ---
st.subheader("Export")

st.write("One row per student: criterion scores, total and status.")

st.download_button(
    "Download Excel",
    data=build_report_xlsx(
        [(str(c.id), c.name, c.max_points) for c in criteria], rows
    ),
    file_name=f"report_assignment_{assignment_id}.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    type="primary",
    key="report_xlsx_button",
)

buffer = io.StringIO()
buffer.write("\ufeff")
writer = csv.writer(buffer)
header = (
    ["student"]
    + [c.name for c in criteria]
    + ["total", "status"]
)
writer.writerow(header)
for r in rows:
    writer.writerow(
        [r["student"]]
        + [r["scores"].get(str(c.id), "") for c in criteria]
        + [r["total"] if r["total"] is not None else "", r["status"]]
    )

st.download_button(
    "Download CSV",
    data=buffer.getvalue(),
    file_name=f"report_assignment_{assignment_id}.csv",
    mime="text/csv",
    key="report_csv_button",
)

# --- Table preview ---
st.subheader("All students")
preview = [
    {
        "Student": r["student"],
        **{
            c.name: r["scores"].get(str(c.id), "")
            for c in criteria
        },
        "Total": r["total"],
        "Status": r["status"],
    }
    for r in rows
]
st.dataframe(preview, use_container_width=True)