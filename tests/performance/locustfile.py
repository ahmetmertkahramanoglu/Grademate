"""D4 performance test: many students opening GradeMate at the same time.

Scenario: after the instructor posts the "Your feedback" link in Classroom, a whole class
(50 students) opens GradeMate within a few minutes. Each virtual user loads the app page,
starts Google sign-in and polls the health endpoint; some send a forged OAuth callback,
which must be rejected (400) under load too.

Start the app first (two terminals, see README), then:

    pip install locust
    locust -f tests/performance/locustfile.py --headless --csv results/perf \\
        --csv-full-history --html results/perf.html

By default the test targets a local run (Streamlit on 8501, OAuth server on 8502).
For the Cloudflare tunnel, where both are behind one address, set:

    GRADEMATE_APP_URL=https://<name>.trycloudflare.com
    GRADEMATE_AUTH_URL=https://<name>.trycloudflare.com

The load grows in steps of 10 users every 30 seconds up to 50 users, so the report shows
how the response time changes with the number of users.
"""

import os

from locust import HttpUser, LoadTestShape, between, task

APP_URL = os.getenv("GRADEMATE_APP_URL", "http://localhost:8501").rstrip("/")
AUTH_URL = os.getenv("GRADEMATE_AUTH_URL", "http://localhost:8502").rstrip("/")

STEP_USERS = 10
STEP_SECONDS = 30
MAX_USERS = 50


class Student(HttpUser):
    host = APP_URL
    wait_time = between(1, 3)

    @task(3)
    def open_app(self):
        with self.client.get(f"{APP_URL}/", name="GET / (app page)", catch_response=True) as r:
            if r.status_code != 200 or "<html" not in r.text.lower():
                r.failure(f"unexpected answer {r.status_code}")

    @task(2)
    def start_sign_in(self):
        with self.client.get(
            f"{AUTH_URL}/login",
            name="GET /login (start Google sign-in)",
            allow_redirects=False,
            catch_response=True,
        ) as r:
            location = r.headers.get("location", "")
            if r.status_code not in (302, 303, 307) or "accounts.google.com" not in location:
                r.failure(f"no redirect to Google ({r.status_code})")

    @task(1)
    def health(self):
        with self.client.get(
            f"{APP_URL}/_stcore/health", name="GET /_stcore/health", catch_response=True
        ) as r:
            if r.status_code != 200:
                r.failure(f"unhealthy ({r.status_code})")

    @task(1)
    def forged_callback(self):
        # A callback with a made-up state must never log anyone in.
        with self.client.get(
            f"{AUTH_URL}/callback?state=forged&code=forged",
            name="GET /callback (forged, expect 400)",
            catch_response=True,
        ) as r:
            if r.status_code == 400:
                r.success()
            else:
                r.failure(f"forged callback answered {r.status_code}")


class StepLoad(LoadTestShape):
    """10 more users every 30 s up to 50, then stop."""

    def tick(self):
        run_time = self.get_run_time()
        step = int(run_time // STEP_SECONDS) + 1
        if step > MAX_USERS // STEP_USERS:
            return None
        return step * STEP_USERS, STEP_USERS
