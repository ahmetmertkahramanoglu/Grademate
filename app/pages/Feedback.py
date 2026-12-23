"""Student feedback page: students see only their own returned grades."""

import streamlit as st
from auth_helper import get_factory, require_login, show_class_role

from grademate.db import session_scope
from grademate.models.domain import (
    Assignment,
    AuditEntry,
    Role,
    Submission,
    SubmissionStatus,
    TestOutcome,
)

# Open to every signed-in user: someone who teaches one course can be a student in
# another. The student_id filter below is what limits the page to their own grades.
user = require_login()

st.title("💬 Feedback")
st.write("Here you see only your own returned assignments.")

factory = get_factory()

# --- Only this student's RETURNED submissions ---
# This filter is the security check for Step 20:
# Ahmet can never see Zeynep's feedback, only his own.
with session_scope(factory) as session:
    submissions = (
        session.query(Submission)
        .join(Submission.assignment)
        .join(Assignment.course)
        .filter(
            Submission.student_id == user["id"],
            Submission.status == SubmissionStatus.RETURNED,
            Submission.status != SubmissionStatus.SUPERSEDED,
        )
        .order_by(Submission.id.desc())
        .all()
    )

    rows = []
    for s in submissions:
        approval = s.approval
        # Latest "approved" audit entry holds final_scores
        approved_entry = (
            session.query(AuditEntry)
            .filter(
                AuditEntry.submission_id == s.id,
                AuditEntry.action == "approved",
            )
            .order_by(AuditEntry.id.desc())
            .first()
        )
        final_scores = {}
        if approved_entry:
            final_scores = approved_entry.details.get("final_scores", {})

        proposal = s.proposals[-1] if s.proposals else None
        justifications = {}
        if proposal:
            for score in proposal.scores:
                justifications[score.criterion_id] = score.justification

        # Hidden tests are not shown to students (only visible ones)
        failed_tests = [
            t for t in s.test_results
            if t.outcome != TestOutcome.PASSED and not t.test_case.hidden
        ]

        rows.append(
            {
                "submission_id": s.id,
                "assignment_title": s.assignment.title,
                "course_name": s.assignment.course.name,
                "total": approval.final_total if approval else None,
                "feedback": approval.final_feedback if approval else "",
                "criteria": list(s.assignment.criteria),
                "final_scores": final_scores,
                "justifications": justifications,
                "failed_tests": [
                    {
                        "test_case_id": t.test_case_id,
                        "outcome": t.outcome.value,
                        "stdout": t.stdout,
                    }
                    for t in failed_tests
                ],
                "error_tags": proposal.error_tags if proposal else [],
            }
        )

if not rows:
    st.info("No returned assignments yet. Check back after your teacher returns a grade.")
    st.stop()

# --- Picker: which returned assignment to see ---
options = {
    r["submission_id"]: f"{r['assignment_title']} - {r['course_name']} ({r['total']})"
    for r in rows
}
selected_id = st.selectbox(
    "Select a returned assignment",
    options=list(options),
    format_func=lambda sid: options[sid],
    key="feedback_selected_id",
)

selected = next(r for r in rows if r["submission_id"] == selected_id)
show_class_role(user, selected["course_name"], Role.STUDENT)

st.subheader(f"{selected['assignment_title']} - {selected['course_name']}")
st.write(f"**Total: {selected['total']}**")

st.subheader("Feedback")
st.write(selected["feedback"] or "No feedback yet.")

st.subheader("Criterion scores")
for criterion in selected["criteria"]:
    # final_scores keys are strings: {"9": 85.0}
    score = selected["final_scores"].get(str(criterion.id))
    reason = selected["justifications"].get(criterion.id, "")

    if score is None:
        st.write(f"{criterion.name} (max {criterion.max_points}): -")
    else:
        st.write(
            f"{criterion.name} (max {criterion.max_points}): **{score}**"
        )
    if reason:
        st.caption(f"Reason: {reason}")

st.subheader("What went wrong?")
if selected["error_tags"]:
    for tag in selected["error_tags"]:
        st.write(f"- {tag}")

if not selected["failed_tests"]:
    st.write("All tests passed!")
else:
    for t in selected["failed_tests"]:
        st.write(f"Test {t['test_case_id']}: {t['outcome']}")
        if t["stdout"]:
            st.code(t["stdout"][:1000])