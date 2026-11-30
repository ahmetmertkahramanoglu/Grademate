# GradeMate

AI-assisted grading and feedback for Google Classroom. Instructors create assignments
in GradeMate; student submissions are evaluated against a rubric, and proposed grades
and feedback are returned to students only after instructor approval.

## Team 5
- Sude Yılmaz – Infrastructure and integration lead
- Ahmet Mert Kahramanoğlu – AI evaluation lead
- Zeynep Şüheda Kaya – UI, reporting and test data lead

## Tech stack
Python 3.11, Streamlit, Google Classroom & Drive APIs, SQLite (SQLAlchemy), APScheduler,
LLM API, Docker, Cloudflare Tunnel

## Project structure
```
app/                 Streamlit pages
grademate/
  config.py          settings from .env
  models/            database models (SDD Figure 4)
  services/          auth, assignments, sync, evaluation, grades, reports
  gateways/          Google Classroom, Google Drive, LLM API
tests/               pytest tests
docs/decisions/      short decision records
```

## Setup
1. Install Python 3.11, Git and Docker Desktop.
2. Clone the repository and create a virtual environment:
   ```
   python -m venv .venv
   .venv\Scripts\activate        # Windows
   source .venv/bin/activate     # macOS / Linux
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and fill in the values. Never commit `.env`.
4. Check that everything works: `ruff check .` and `pytest`.

## Workflow
- `main` is protected: it always contains a working version; no direct pushes.
- `develop` collects finished features; merged into `main` when stable.
- One branch per task, named by issue: `feature/5-db-models`, `fix/27-json-validation`.
- Every pull request references its issue, passes CI (ruff + pytest) and is approved by
  one member other than its author.
- Tasks are tracked on the GitHub Projects board.

## Documents
- `Team5_D1_SDP.pdf` – Software Development Plan
- `Team5_D2_SRS.pdf` – Software Requirements Specification
