import streamlit as st

st.set_page_config(page_title="GradeMate", page_icon="🎓", layout="wide")

st.title("🎓 GradeMate")
st.write(
    "AI-assisted grading assistant working alongside Google Classroom. "
    "The AI only proposes grades. No grade reaches a student without instructor approval."
)

st.info("👈 Use the pages on the left: Assignments - Review - Report - Feedback")

col1, col2, col3 = st.columns(3)
with col1:
    st.metric("Active assignments", "0")
with col2:
    st.metric("Waiting for review", "0")
with col3:
    st.metric("Returned", "0")

st.divider()
st.subheader("How it will work")
st.markdown("""
1. **Assignments** - Create an assignment, add rubric + test cases, publish to Classroom (Steps 8, 10)
2. **Review** - Edit the AI proposal, approve / approve in batch (Step 18)
3. **Report** - Class report + CSV export (Step 22)
4. **Feedback** - Student sees only their own feedback (Step 20)
""")
st.caption("Skeleton - Step 4: Each page has only a title and a placeholder.")