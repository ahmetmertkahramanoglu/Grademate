import streamlit as st

st.set_page_config(page_title="GradeMate", page_icon="🎓", layout="wide")

st.title("🎓 GradeMate")
st.write(
    "AI-assisted grading assistant working alongside "
    "Google Classroom. The AI only proposes grades. "
    "No grade reaches a student without approval."
)
st.info("👈 Use the pages on the left.")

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
    "3. **Report** - Class report + CSV (Step 22)\n"
    "4. **Feedback** - Student sees own feedback (Step 20)"
)
st.caption("Skeleton - Step 4")