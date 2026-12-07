import streamlit as st
from auth_helper import require_role

from grademate.models.domain import Role

st.set_page_config(page_title="GradeMate - Report", page_icon="🎓")

require_role(Role.INSTRUCTOR)

st.title("📊 Report")
st.info("🚧 Coming soon - Step 4 skeleton.")
st.write("Class report will be here.")
st.write("Averages, top 3 error tags, CSV. (Step 22)")