"""Review panel: inspect AI proposals and approve grades."""

import streamlit as st
from auth_helper import get_factory, require_role, show_class_role

from grademate.db import session_scope
from grademate.models.domain import (
    Assignment,
    Course,
    Role,
    Submission,
    SubmissionStatus,
    User,
)
from grademate.services.grade_service import GradeReturnError, GradeService

user = require_role(Role.INSTRUCTOR)

st.title("🔍 Review")
st.write("Review AI proposals, edit scores and feedback, then approve.")

factory = get_factory()

# --- Course + assignment pickers (same pattern as Assignments.py) ---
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
    key="review_course_id",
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
    key="review_assignment_id",
)

# --- Status filter ---
status_filter = st.selectbox(
    "Status filter",
    options=[
        "All reviewable",
        SubmissionStatus.READY_FOR_REVIEW.value,
        SubmissionStatus.NEEDS_MANUAL_REVIEW.value,
        SubmissionStatus.APPROVED.value,
        SubmissionStatus.RETURNED.value,
    ],
    key="review_status_filter",
)

# --- Load submissions + latest proposal inside the session ---
with session_scope(factory) as session:
    query = (
        session.query(Submission)
        .filter(
            Submission.assignment_id == assignment_id,
            Submission.status != SubmissionStatus.SUPERSEDED,
        )
    )
    if status_filter != "All reviewable":
        query = query.filter(
            Submission.status == SubmissionStatus(status_filter)
        )
    submissions = query.order_by(Submission.id).all()

    rows = []
    for s in submissions:
        proposal = s.proposals[-1] if s.proposals else None
        rows.append(
            {
                "id": s.id,
                "student": s.student.display_name,
                "status": s.status.value,
                "ai_total": proposal.total if proposal else None,
                "valid": proposal.is_valid if proposal else False,
                "manual_reason": proposal.manual_reason if proposal else None,
                "has_approval": s.approval is not None,
            }
        )

if not rows:
    st.info("No submissions match this filter.")
    st.stop()

left, right = st.columns([1, 2])

# --- Left: submission list ---
with left:
    st.subheader("Submissions")

    selected_id = st.radio(
        "Select a submission",
        options=[r["id"] for r in rows],
        format_func=lambda sid: next(
            f"{r['student']} - {r['status']}"
            + (f" (AI: {r['ai_total']})" if r["ai_total"] is not None else "")
            for r in rows
            if r["id"] == sid
        ),
        key="review_selected_id",
    )

    st.divider()
    st.subheader("Batch approve")

    batch_candidates = [
        r for r in rows
        if r["status"] == SubmissionStatus.READY_FOR_REVIEW.value
        and r["valid"]
    ]
    batch_options = {
        r["id"]: f"{r['student']} (AI: {r['ai_total']})"
        for r in batch_candidates
    }

    if not batch_options:
        st.info(
            "No READY_FOR_REVIEW submissions with a valid proposal. "
            "NEEDS_MANUAL_REVIEW submissions are never batch-approved."
        )
    else:
        batch_ids = st.multiselect(
            "Select submissions to approve together",
            options=list(batch_options),
            format_func=lambda sid: batch_options[sid],
            key="review_batch_ids",
        )
        if st.button("Batch approve", key="review_batch_button"):
            if not batch_ids:
                st.error("Select at least one submission.")
            else:
                try:
                    with session_scope(factory) as session:
                        approvals = GradeService(session).approve_batch(
                            submission_ids=batch_ids,
                            user_id=user["id"],
                        )
                    st.success(f"Approved {len(approvals)} submissions.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

# --- Right: selected submission detail ---
with right:
    selected_row = next(r for r in rows if r["id"] == selected_id)
    st.subheader(f"{selected_row['student']} - {selected_row['status']}")

    if selected_row["manual_reason"]:
        st.warning(f"Needs manual review: {selected_row['manual_reason']}")

    with session_scope(factory) as session:
        submission = session.get(Submission, selected_id)
        assignment = session.get(Assignment, assignment_id)
        criteria = list(assignment.criteria)
        proposal = submission.proposals[-1] if submission.proposals else None
        test_results = list(submission.test_results)
        approval = submission.approval

        detail = {
            "status": submission.status,
            "proposal_id": proposal.id if proposal else None,
            "proposal_total": proposal.total if proposal else None,
            "proposal_feedback": proposal.feedback if proposal else "",
            "proposal_valid": proposal.is_valid if proposal else False,
            "scores": {
                score.criterion_id: score for score in proposal.scores
            } if proposal else {},
            "test_results": [
                {
                    "test_case_id": t.test_case_id,
                    "outcome": t.outcome.value,
                    "stdout": t.stdout,
                    "duration_ms": t.duration_ms,
                }
                for t in test_results
            ],
            "approval_total": approval.final_total if approval else None,
            "approval_feedback": approval.final_feedback if approval else None,
        }

    if detail["proposal_id"] is None:
        st.info("No AI proposal yet for this submission.")
        st.stop()

    if not detail["proposal_valid"]:
        st.warning("This AI proposal is marked invalid. Review carefully.")

    st.subheader("AI proposal")
    st.write(f"AI total: **{detail['proposal_total']}**")

    st.subheader("Test results")
    if not detail["test_results"]:
        st.info("No test results yet.")
    else:
        for t in detail["test_results"]:
            st.write(
                f"Test {t['test_case_id']}: {t['outcome']} "
                f"({t['duration_ms']} ms)"
            )
            if t["stdout"]:
                st.code(t["stdout"][:500])

    st.subheader("Edit scores and feedback")

    edited_scores = {}
    for criterion in criteria:
        existing = detail["scores"].get(criterion.id)
        edited_scores[criterion.id] = st.number_input(
            f"{criterion.name} (max {criterion.max_points})",
            min_value=0.0,
            max_value=float(criterion.max_points),
            value=float(existing.score) if existing else 0.0,
            key=f"review_score_{selected_id}_{criterion.id}",
        )
        if existing:
            st.caption(f"AI reason: {existing.justification}")

    edited_total = sum(edited_scores.values())
    st.write(f"Edited total: **{edited_total}**")

    edited_feedback = st.text_area(
        "Feedback",
        value=detail["proposal_feedback"],
        key=f"review_feedback_{selected_id}",
    )

    # --- Approve (single) ---
    if detail["status"] in (
        SubmissionStatus.READY_FOR_REVIEW,
        SubmissionStatus.NEEDS_MANUAL_REVIEW,
    ):
        if st.button("Approve", type="primary", key="review_approve"):
            try:
                with session_scope(factory) as session:
                    approval = GradeService(session).approve(
                        submission_id=selected_id,
                        scores=edited_scores,
                        feedback=edited_feedback,
                        user_id=user["id"],
                    )
                    approved_total = approval.final_total
                st.success(f"Approved with total {approved_total}.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    # --- Return grade (separate session, after approval) ---
    if detail["status"] == SubmissionStatus.APPROVED:
        st.info(
            f"Approved with total {detail['approval_total']}. "
            "Now return the grade to Classroom."
        )
        if st.button("Return grade to Classroom", key="review_return"):
            try:
                with session_scope(factory) as session:
                    approval = GradeService(session).return_grade(
                        submission_id=selected_id,
                        user_id=user["id"],
                    )
                st.success(
                    f"Grade returned! Total {approval.final_total}."
                )
                st.rerun()
            except GradeReturnError as exc:
                st.error(str(exc))
                if exc.retryable:
                    st.info("This error looks retryable. Try again.")
                else:
                    st.info("Sign in again, then try again.")
            except ValueError as exc:
                st.error(str(exc))

    if detail["status"] == SubmissionStatus.RETURNED:
        st.success(
            f"Grade already returned. Final total: "
            f"{detail['approval_total']}"
        )