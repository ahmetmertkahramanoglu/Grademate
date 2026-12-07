"""Step 13: run student code safely inside a Docker container (SDD Figure 5, SandboxRunner).

Each test case runs in a fresh, throw-away container:
- no network access,
- 256 MB memory limit and at most 64 processes,
- read-only file system (the code folder is mounted read-only),
- 10 second time limit,
- runs as the unprivileged "nobody" user.

The program gets the test input on stdin; its stdout is compared with the expected output.
"""

import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from grademate.models.domain import TestOutcome

DEFAULT_IMAGE = "python:3.11-slim"
MAX_OUTPUT_CHARS = 10_000  # keep stored output small


@dataclass(frozen=True)
class SandboxResult:
    outcome: TestOutcome
    stdout: str
    duration_ms: int
    detail: str = ""  # short explanation, e.g. "exit code 1"


def outputs_match(actual: str, expected: str) -> bool:
    """Compare outputs, ignoring trailing spaces and blank lines at the end."""

    def normalize(text: str) -> str:
        lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
        return "\n".join(lines).strip()

    return normalize(actual) == normalize(expected)


class SandboxRunner:
    def __init__(
        self,
        client=None,
        image: str = DEFAULT_IMAGE,
        timeout_s: int = 10,
        memory_mb: int = 256,
    ):
        # client is a docker.DockerClient; tests pass a fake one
        self._client = client
        self.image = image
        self.timeout_s = timeout_s
        self.memory_mb = memory_mb

    @property
    def client(self):
        if self._client is None:
            import docker  # imported here so the rest of the app works without Docker

            self._client = docker.from_env()
        return self._client

    def run(self, code: str, stdin: str, expected_output: str) -> SandboxResult:
        """Run one test case and return its outcome."""
        with tempfile.TemporaryDirectory(prefix="grademate-") as tmp:
            Path(tmp, "main.py").write_text(code, encoding="utf-8")
            Path(tmp, "input.txt").write_text(stdin or "", encoding="utf-8")
            # The container runs as "nobody", so it must be able to read the mounted files.
            # (On Linux the temp folder is private to the current user by default.)
            os.chmod(tmp, 0o755)
            for name in ("main.py", "input.txt"):
                os.chmod(Path(tmp, name), 0o644)

            started = time.monotonic()
            container = self.client.containers.run(
                self.image,
                ["sh", "-c", "python -B /code/main.py < /code/input.txt"],
                volumes={tmp: {"bind": "/code", "mode": "ro"}},
                network_disabled=True,
                mem_limit=f"{self.memory_mb}m",
                memswap_limit=f"{self.memory_mb}m",
                pids_limit=64,
                read_only=True,
                user="65534:65534",  # "nobody"
                detach=True,
            )
            try:
                try:
                    status = container.wait(timeout=self.timeout_s)
                except Exception:  # the Docker SDK raises a requests timeout here
                    container.kill()
                    return SandboxResult(
                        TestOutcome.TIMEOUT,
                        "",
                        int((time.monotonic() - started) * 1000),
                        f"time limit of {self.timeout_s} s exceeded",
                    )

                duration_ms = int((time.monotonic() - started) * 1000)
                stdout = container.logs(stdout=True, stderr=False).decode("utf-8", "replace")
                stdout = stdout[:MAX_OUTPUT_CHARS]
                exit_code = status.get("StatusCode", 1)

                if exit_code != 0:
                    stderr = container.logs(stdout=False, stderr=True).decode("utf-8", "replace")
                    last_line = stderr.strip().splitlines()[-1] if stderr.strip() else ""
                    detail = f"exit code {exit_code}"
                    if exit_code == 137:
                        detail += " (killed, probably over the memory limit)"
                    if last_line:
                        detail += f": {last_line[:200]}"
                    return SandboxResult(TestOutcome.ERROR, stdout, duration_ms, detail)

                if outputs_match(stdout, expected_output):
                    return SandboxResult(TestOutcome.PASSED, stdout, duration_ms)
                return SandboxResult(TestOutcome.FAILED, stdout, duration_ms, "output differs")
            finally:
                container.remove(force=True)
