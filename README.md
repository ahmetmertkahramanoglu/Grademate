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
LLM API, Docker, Cloudflare Tunnel, Caddy (reverse proxy), Starlette and Uvicorn (OAuth callback server)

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
Caddyfile            reverse proxy configuration for public HTTPS access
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

### Configuration (`.env`)

| Setting | What it is | Example |
|---|---|---|
| `GOOGLE_CLIENT_SECRET_FILE` | OAuth client file from Google Cloud, kept outside git | `client_secret.json` |
| `PUBLIC_BASE_URL` | Address students and the instructor open (no trailing slash); also used in the "Your feedback" link | `http://localhost:8501` |
| `GOOGLE_REDIRECT_URI` | OAuth callback; must match a redirect URI registered in Google Cloud | `http://localhost:8502/callback` |
| `DATABASE_URL` | SQLite database file | `sqlite:///data/grademate.db` |
| `LLM_API_KEY` | Gemini API key from Google AI Studio; without it, submissions are collected but not evaluated | |
| `LLM_MODEL` | Gemini model | `gemini-3.5-flash-lite` |
| `SYNC_INTERVAL_MINUTES` | How often new submissions are collected and evaluated | `3` |

Docker Desktop must be running for evaluation: student code runs in a container with
no network, 10 seconds and 256 MB per test.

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
python -m streamlit run app/Home.py --server.address 127.0.0.1 --server.port 8501 --server.headless true
```

Open `http://localhost:8501` and select **Sign in with Google**.

Instructors can view their active Google Classroom courses after signing in.

### Security notes

- Never commit `.env`, `client_secret.json`, `tokens/`, or local database files.
- Google OAuth credentials are stored locally in `tokens/`.
- The Google OAuth application is currently in Testing mode.
- Both servers must remain running during local development.

- For public HTTPS access, follow the demo guide below.

## Running GradeMate for a public demo (Cloudflare Tunnel)

GradeMate supports temporary public HTTPS access through a Cloudflare Quick
Tunnel. Remote users can access the application using a web browser without
installing GradeMate on their own devices.

### Architecture

The application uses two local services: Streamlit on port 8501 and the
OAuth server on port 8502. Caddy provides a single local entry point on
port 8080.

```text
Remote browser (HTTPS)
        |
Cloudflare Quick Tunnel
        |
Caddy (127.0.0.1:8080)
        |
        +-- /login and /callback --> OAuth server (127.0.0.1:8502)
        |
        +-- All other requests ---> Streamlit (127.0.0.1:8501)
```

Caddy routes OAuth requests and Streamlit traffic through the same public
hostname, including Streamlit WebSocket connections.

Unlike the direct Streamlit tunnel illustrated in SDD Figure 14, this
configuration uses a reverse proxy because the OAuth callback server runs
as a separate service.

### Step 1 — Prepare the environment

- Complete the repository setup described above.
- Start Docker Desktop and wait until the Docker engine is running.
- Ensure that the Google OAuth client file and Gemini API key are configured.
- Install Caddy and cloudflared on the host computer.

On Windows, these tools can be installed using:

```powershell
winget install --id CaddyServer.Caddy -e
winget install --id Cloudflare.cloudflared -e
```

Restart the terminal if necessary and verify the installations:

```powershell
caddy version
cloudflared --version
docker version
```

Open four terminals in the project root. Activate the Python virtual
environment in the OAuth and Streamlit terminals.

### Step 2 — Start the reverse proxy

Terminal 1 — Caddy:

```powershell
caddy validate --config Caddyfile --adapter caddyfile
caddy run --config Caddyfile --adapter caddyfile
```

Keep this terminal running.

### Step 3 — Create a Cloudflare Quick Tunnel

Terminal 2 — Cloudflared:

```powershell
cloudflared tunnel --url http://127.0.0.1:8080
```

Wait for the generated HTTPS URL and a successful
`Registered tunnel connection` message.

The generated URL will have the following format:

```text
https://<generated-hostname>.trycloudflare.com
```

Keep this terminal running. The URL is temporary and may change whenever
a new Quick Tunnel is created.

### Step 4 — Configure Google OAuth

In the GradeMate Google Cloud project, open the OAuth Web Client settings.

Add the following authorized redirect URI, replacing the placeholder
with the actual generated hostname:

```text
https://<generated-hostname>.trycloudflare.com/callback
```

Save the changes. Keep the existing localhost redirect URI so that
local development remains available:

```text
http://localhost:8502/callback
```

Remove obsolete Quick Tunnel redirect URIs when they are no longer needed.

While the OAuth application is in Testing mode, every demo participant
must be registered as a Google OAuth test user.

### Step 5 — Update the environment configuration

Update only the following values in the local `.env` file:

```dotenv
PUBLIC_BASE_URL=https://<generated-hostname>.trycloudflare.com
GOOGLE_REDIRECT_URI=https://<generated-hostname>.trycloudflare.com/callback
```

Replace the placeholder with the actual hostname. Do not change the
existing database, API key, or synchronization settings.

Never commit the actual `.env` file.

### Step 6 — Start the application services

Terminal 3 — OAuth callback server:

```powershell
python -m uvicorn grademate.services.oauth_callback:app --host 127.0.0.1 --port 8502 --no-access-log
```

Terminal 4 — Streamlit application:

```powershell
python -m streamlit run app/Home.py --server.address 127.0.0.1 --server.port 8501 --browser.serverAddress <generated-hostname>.trycloudflare.com --browser.serverPort 443 --server.headless true
```

Replace `<generated-hostname>` with the actual hostname before running
the command. Do not include `https://` in the `--browser.serverAddress`
argument.

Keep all four terminals and Docker Desktop running throughout the demo.

The submission synchronization scheduler starts automatically when the
GradeMate home page is executed. Its default interval is 3 minutes
(`SYNC_INTERVAL_MINUTES` in `.env`).

### Step 7 — Verify public access

From an additional terminal, check the public application endpoint:

```powershell
curl.exe -I https://<generated-hostname>.trycloudflare.com
```

Expected result: `200 OK`.

Check the OAuth callback route:

```powershell
curl.exe -i https://<generated-hostname>.trycloudflare.com/callback
```

Expected result: `400 Bad Request` with `Invalid OAuth callback.`

This response is expected because the request does not contain valid
OAuth parameters. It confirms that the callback endpoint is reachable,
not that a complete OAuth login has succeeded.

Open the public HTTPS URL in a browser and select **Sign in with Google**.

Verify that:

- An instructor can sign in and view their Google Classroom courses.
- A student can sign in and receive the Student role.
- A remote device can access the application using a separate network.

A private browser window is recommended for clean login testing, but
is not required for normal application use.

### Troubleshooting

- If the public hostname cannot be resolved, check the cloudflared
  terminal and verify that the tunnel connection is still registered.
- If the public endpoint returns 502, check Caddy and both local
  application services.
- If Google reports a redirect URI mismatch, verify that the authorized
  redirect URI and `GOOGLE_REDIRECT_URI` match exactly.
- If Google denies access in Testing mode, verify that the account is
  registered as an OAuth test user.
- If the network connection changes or drops, the Quick Tunnel may
  become unavailable. Create a new tunnel if the existing tunnel
  cannot reconnect.
- Cloudflare Tunnel uses outbound port 7844 for QUIC (UDP) or
  HTTP/2 (TCP). Depending on the network, one transport may be
  unavailable. If necessary, try an available transport:

```powershell
cloudflared tunnel --protocol quic --url http://127.0.0.1:8080
```

```powershell
cloudflared tunnel --protocol http2 --url http://127.0.0.1:8080
```

Do not disable security software or bypass institutional network policies
to establish a tunnel.

Whenever a new public URL is generated:

1. Update the authorized redirect URI in Google Cloud Console.
2. Update both URL settings in `.env`.
3. Restart the OAuth and Streamlit services with the new configuration.
4. Verify public access and Google login again.

### Return to local development

Stop the cloudflared, Caddy, OAuth and Streamlit processes using Ctrl+C.

Restore the following values in `.env`:

```dotenv
PUBLIC_BASE_URL=http://localhost:8501
GOOGLE_REDIRECT_URI=http://localhost:8502/callback
```

Restart the OAuth and Streamlit services using the local commands in
the preceding section.

Open `http://localhost:8501`. Caddy and cloudflared are not required
for local development.

### Demo security and limitations

- Public browser traffic uses HTTPS through Cloudflare.
- All local services bind to the loopback interface.
- OAuth access logging is disabled, and Caddy HTTP error logging is
  excluded to reduce the risk of logging sensitive OAuth query parameters.
- Streamlit's default CORS and XSRF protections remain enabled.
- Never commit `.env`, `client_secret.json`, `tokens/`, or local databases.
- Share the temporary public URL only with intended demo participants.
- Keep the host computer awake and connected to a stable network.
- Quick Tunnels do not provide a guaranteed uptime or permanent URL. For a
  permanent address, see "Fixed public address (Cloudflare Named Tunnel)" below.
- Stop the tunnel when the demo is finished.
- This configuration is intended for development and course demonstrations,
  not production deployment.


## Fixed public address (Cloudflare Named Tunnel)

A Quick Tunnel gets a new `trycloudflare.com` address every time it starts, so the
Google redirect URI, `.env` and the "Your feedback" links in published assignments
must be updated after each restart. A Named Tunnel keeps the same address, for
example `https://grademate.example.com`, so these settings are made only once.

The application still runs on the host computer: when it is off, the address shows
a Cloudflare error page and comes back by itself when the computer is on again.
Submissions are not lost; they wait in Classroom until the next synchronization.

### Prerequisites

- A Cloudflare account (the free plan is enough).
- A domain added to that account, with its nameservers pointing to Cloudflare.
  The domain can be bought from Cloudflare Registrar or from another registrar.
- Caddy installed as in Step 1 above. cloudflared is installed by Step B below.

### Step A — Create the tunnel

1. In the Cloudflare dashboard, open the **Tunnels** page (under Networks /
   Networking, depending on the dashboard version).
2. Create a tunnel of type **Cloudflared** and name it `grademate`.

### Step B — Install the connector on the host computer

The dashboard shows an install command that contains a token. On Windows, open
PowerShell **as Administrator** and run it:

```powershell
cloudflared service install <TOKEN-FROM-THE-DASHBOARD>
```

This installs cloudflared as a Windows service: it starts with the computer and
reconnects by itself. The dashboard shows the tunnel as **Healthy** when it is
connected.

The token gives access to the tunnel. Never commit it, paste it into an issue or
share it in chat.

### Step C — Publish the application

In the tunnel's settings, add a public hostname (published application route):

| Field | Value |
|---|---|
| Subdomain | `grademate` |
| Domain | your domain, e.g. `example.com` |
| Service | `HTTP` · `127.0.0.1:8080` (Caddy) |

### Step D — Configure Google OAuth and `.env` (once)

Add this authorized redirect URI to the OAuth Web Client in Google Cloud Console:

```text
https://grademate.example.com/callback
```

Set these values in `.env`:

```dotenv
PUBLIC_BASE_URL=https://grademate.example.com
GOOGLE_REDIRECT_URI=https://grademate.example.com/callback
```

### Step E — Start GradeMate

Start Docker Desktop, then Caddy (Step 2 above) and the OAuth server (Step 6,
Terminal 3). No cloudflared terminal is needed: the service is already running.
Start Streamlit with the fixed hostname:

```powershell
python -m streamlit run app/Home.py --server.address 127.0.0.1 --server.port 8501 --browser.serverAddress grademate.example.com --browser.serverPort 443 --server.headless true
```

Open the address in a browser once: the synchronization scheduler starts when the
home page runs. Verify public access as in Step 7 above, using the fixed address.

### Removing the tunnel

```powershell
cloudflared service uninstall
```

Then delete the tunnel and its public hostname in the Cloudflare dashboard.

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
- `Team5_D3_SDD.pdf` – Software Design Document
- `Team5_D4_TPI.pdf` – Test Plan and Implementation
- `docs/accuracy.md` – AI grading accuracy on 30 hand-graded files
- `docs/performance.md` – load test with 50 users (`tests/performance/locustfile.py`)
- `docs/decisions/` – decision records
