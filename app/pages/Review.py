import streamlit as st
from auth_helper import require_role

from grademate.models.domain import Role

st.set_page_config(page_title="GradeMate - Review", page_icon="🎓")

require_role(Role.INSTRUCTOR)

st.title("🔍 Review")
st.info("🚧 Coming soon - Step 4 skeleton.")
st.write("AI proposal review will be here.")
st.write("List on the left, scores on the right. (Step 18)")