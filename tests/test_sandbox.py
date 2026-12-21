import os
import shutil
import subprocess

import pytest

from grademate.models.domain import TestOutcome
from grademate.services.sandbox import SandboxRunner, outputs_match


class FakeContainer:
    def __init__(self, exit_code=0, stdout=b"", stderr=b"", hang=False):
        self.exit_code, self.stdout, self.stderr, self.hang = exit_code, stdout, stderr, hang
        self.killed = self.removed = False

    def wait(self, timeout):
        if self.hang:
            raise TimeoutError("read timed out")
        return {"StatusCode": self.exit_code}

    def logs(self, stdout=True, stderr=False):
        return self.stdout if stdout else self.stderr

    def kill(self):
        self.killed = True

    def remove(self, force=False):
        self.removed = True


class FakeClient:
    def __init__(self, container):
        self.container = container
        self.run_kwargs = None
        self.containers = self

    def run(self, image, command, **kwargs):
        self.run_kwargs = {"image": image, "command": command, **kwargs}
        folder = next(iter(kwargs["volumes"]))
        self.modes = {
            name: os.stat(os.path.join(folder, name)).st_mode & 0o777
            for name in (".", "main.py", "input.txt")
        }
        return self.container


def run_with(container, expected="120"):
    client = FakeClient(container)
    result = SandboxRunner(client=client).run("print(120)", "", expected)
    return result, client


def test_passed_when_output_matches():
    result, _ = run_with(FakeContainer(stdout=b"120\n"))
    assert result.outcome is TestOutcome.PASSED


def test_failed_when_output_differs():
    result, _ = run_with(FakeContainer(stdout=b"119\n"))
    assert result.outcome is TestOutcome.FAILED
    assert result.stdout == "119\n"


def test_error_on_non_zero_exit():
    result, _ = run_with(FakeContainer(exit_code=1, stderr=b"Traceback\nZeroDivisionError: x"))
    assert result.outcome is TestOutcome.ERROR
    assert "ZeroDivisionError" in result.detail


def test_timeout_kills_container():
    container = FakeContainer(hang=True)
    result, _ = run_with(container)
    assert result.outcome is TestOutcome.TIMEOUT
    assert container.killed


def test_container_is_locked_down_and_always_removed():
    container = FakeContainer(stdout=b"120")
    _, client = run_with(container)
    kwargs = client.run_kwargs
    assert kwargs["image"] == "python:3.11-slim"
    assert kwargs["network_disabled"] is True
    assert kwargs["mem_limit"] == "256m"
    assert kwargs["read_only"] is True
    assert list(kwargs["volumes"].values())[0]["mode"] == "ro"
    assert container.removed


def test_mounted_files_are_readable_by_nobody():
    _, client = run_with(FakeContainer(stdout=b"120"))
    if os.name == "posix":  # Windows has no Unix file modes
        assert client.modes == {".": 0o755, "main.py": 0o644, "input.txt": 0o644}


def test_outputs_match_ignores_trailing_whitespace():
    assert outputs_match("2.0 \r\n\n", "2.0")
    assert not outputs_match("2", "2.0")


# --- real Docker: runs only where the Docker daemon is available ---------------------


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


needs_docker = pytest.mark.skipif(not docker_available(), reason="Docker is not running")


@needs_docker
def test_real_docker_passed():
    code = "def f(n):\n    return 1 if n == 0 else n * f(n - 1)\nprint(f(int(input())))\n"
    assert SandboxRunner().run(code, "5\n", "120").outcome is TestOutcome.PASSED


@needs_docker
def test_real_docker_infinite_loop_times_out():
    result = SandboxRunner(timeout_s=3).run("while True:\n    pass\n", "", "x")
    assert result.outcome is TestOutcome.TIMEOUT


@needs_docker
def test_real_docker_has_no_network():
    code = "import urllib.request\nurllib.request.urlopen('http://example.com', timeout=3)\n"
    assert SandboxRunner().run(code, "", "").outcome is TestOutcome.ERROR
