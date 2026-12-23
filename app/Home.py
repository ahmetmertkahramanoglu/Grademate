import streamlit as st
from auth_helper import get_current_user, get_factory, logout
from scheduler_helper import get_sync_scheduler

from grademate.config import load_settings
from grademate.db import session_scope
from grademate.models.domain import Role
from grademate.services.course_service import (
    fetch_instructor_courses,
    fetch_student_courses,
    sync_instructor_courses,
)

st.set_page_config(
    page_title="GradeMate",
    page_icon="📋",
    layout="wide",
)

# Start the shared background submission scheduler.
get_sync_scheduler()

st.title("📋 GradeMate")
st.write(
    "AI-assisted grading assistant working alongside "
    "Google Classroom. The AI only proposes grades. "
    "No grade reaches a student without approval."
)

user = get_current_user()

if user is None:
    st.subheader("Welcome to GradeMate")

    st.write("Sign in with your Google account to access your Google Classroom courses.")

    st.link_button(
        "Sign in with Google",
        load_settings().google_login_url,
        type="primary",
    )

    st.info("Please use a Google account registered for GradeMate testing.")

    st.stop()

with st.sidebar:
    st.subheader("Account")
    st.write(user["display_name"])
    st.caption(user["email"])
    # Filled in below, once the courses of an instructor are loaded
    class_picker = st.empty()
    role_label = st.empty()
    role_label.write(f"Role: {user['role'].value.title()}")

    if st.button("Sign out"):
        logout()

st.success(f"Welcome, {user['display_name']}!")

st.info("👈 Use the pages on the left.")
if user["role"] is Role.INSTRUCTOR:
    st.subheader("Your Google Classroom courses")

    if "classroom_courses" not in st.session_state:
        try:
            with st.spinner("Loading Google Classroom courses..."):
                courses = fetch_instructor_courses(user["id"])

                with session_scope(get_factory()) as session:
                    sync_instructor_courses(
                        session,
                        user["id"],
                        courses,
                    )

                st.session_state["classroom_courses"] = courses

        except Exception:
            st.error("Could not load Google Classroom courses. Please try again or sign in again.")

    if "classroom_courses" in st.session_state:
        courses = st.session_state["classroom_courses"]

        if not courses:
            st.info("No active Google Classroom courses found.")

        else:
            for course in courses:
                course_name = course["name"]

                if course["section"]:
                    course_name += f" ({course['section']})"

                st.write(f"- {course_name}")

    if st.button("Refresh courses"):
        st.session_state.pop("classroom_courses", None)
        st.session_state.pop("student_courses", None)
        st.rerun()

    # An instructor can also be a student in someone else's course
    if "student_courses" not in st.session_state:
        try:
            st.session_state["student_courses"] = fetch_student_courses(user["id"])
        except Exception:
            st.warning("Could not check the courses you are a student in.")

    student_courses = st.session_state.get("student_courses", [])

    if student_courses:
        st.subheader("Courses you are a student in")

        for course in student_courses:
            section = f" ({course['section']})" if course["section"] else ""
            st.write(f"- {course['name']}{section}")

        st.page_link("pages/Feedback.py", label="See your feedback", icon="💬")

    # The role belongs to a class, so show the one for the class picked in the sidebar
    classes = {}
    for class_role, class_list in (
        (Role.INSTRUCTOR, st.session_state.get("classroom_courses", [])),
        (Role.STUDENT, student_courses),
    ):
        for course in class_list:
            section = f" ({course['section']})" if course["section"] else ""
            classes[course["classroom_course_id"]] = (f"{course['name']}{section}", class_role)

    if classes:
        # Streamlit forgets a widget's value on other pages, so keep our own copy
        remembered = st.session_state.get("selected_class")
        if "home_class" not in st.session_state and remembered in classes:
            st.session_state["home_class"] = remembered

        selected_class = class_picker.selectbox(
            "Class",
            options=list(classes),
            format_func=lambda cid: classes[cid][0],
            key="home_class",
        )
        st.session_state["selected_class"] = selected_class
        role_label.write(f"Role: {classes[selected_class][1].value.title()}")

    st.divider()

col1, col2, col3 = st.columns(3)

with col1:
    st.metric("Active assignments", "0")

with col2:
    st.metric("Waiting for review", "0")

with col3:
    st.metric("Returned", "0")

st.divider()
st.subheader("How it will work")

st.markdown(
    "1. **Assignments** - Create, add rubric, publish (Steps 8, 10)\n"
    "2. **Review** - Edit proposal, approve (Step 18)\n"
    "3. **Report** - Class report + Excel/CSV (Step 22)\n"
    "4. **Feedback** - Student sees own feedback (Step 20)"
)

st.caption("GradeMate - Google Classroom Integration")
