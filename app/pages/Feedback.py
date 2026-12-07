import streamlit as st
from auth_helper import require_role

from grademate.models.domain import Role

st.set_page_config(page_title="GradeMate - Feedback", page_icon="🎓")

require_role(Role.STUDENT)

st.title("💬 Feedback")
st.info("🚧 Coming soon - Step 4 skeleton.")
st.write("Student sees only own feedback here. (Step 20)")