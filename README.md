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
LLM API, Docker, Cloudflare Tunnel, Starlette and Uvicorn (OAuth callback server)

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

## Running GradeMate with Google OAuth

### Google OAuth configuration

- Place the shared `client_secret.json` file in the project root.
- Use a Google account registered as a test user in the GradeMate Google Cloud project.
- Ensure that the following redirect URI is registered in the Google OAuth client:
  `http://localhost:8502/callback`
- Ensure that your local `.env` contains the following settings:

```
GOOGLE_CLIENT_SECRET_FILE=client_secret.json
PUBLIC_BASE_URL=http://localhost:8501
GOOGLE_REDIRECT_URI=http://localhost:8502/callback
```

Keep your other existing `.env` settings unchanged.

### Start the application

Install the updated dependencies:

```
pip install -r requirements.txt
```

Open two terminals in the project root and activate the virtual environment in both.

Terminal 1 — OAuth callback server:

```
python -m uvicorn grademate.services.oauth_callback:app --host 127.0.0.1 --port 8502 --no-access-log
```

Terminal 2 — Streamlit application:

```
python -m streamlit run app/Home.py
```

Open `http://localhost:8501` and select **Sign in with Google**.

Instructors can view their active Google Classroom courses after signing in.

### Security notes

- Never commit `.env`, `client_secret.json`, `tokens/`, or local database files.
- Google OAuth credentials are stored locally in `tokens/`.
- The Google OAuth application is currently in Testing mode.
- Both servers must remain running during local development.
- The current two-port configuration is for local development. Public HTTPS deployment through Cloudflare Tunnel requires additional routing configuration.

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
