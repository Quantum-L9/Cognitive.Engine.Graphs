"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci, dependencies, supply-chain]
owner: engine-team
status: active
--- /L9_META ---

tools/deps/install_locked.sh survives a short outage while it downloads Core's tool pins.

On 2026-12-25 one HTTP 503 from raw.githubusercontent.com failed a whole CI job, twice in an
hour. These tests run the script's own download step against a server on this machine; only
its waits are skipped.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from tests.contracts._constants import REPO_ROOT

pytestmark = pytest.mark.unit

SCRIPT = (REPO_ROOT / "tools" / "deps" / "install_locked.sh").read_text(encoding="utf-8")
PINS, LOCK = "/pins.txt", "/lock.json"
BODY = {PINS: "# Core\nruff==1.2.3\n", LOCK: json.dumps({"bandit": "4.5.6", "pip-audit": "7.8.9"})}
INSTALLED = "ruff==1.2.3\nbandit==4.5.6\npip-audit==7.8.9\n"
# Replaces the waits, records them and keeps any proxy setting of the host out of the way.
_PRELUDE = """
import os, sys, time
os.environ["no_proxy"] = "*"
time.sleep = lambda seconds: sys.stdout.write(f"wait {seconds}\\n")
"""

DROPPED = 0  # close the connection without an answer
CUT = -1  # promise more bytes than are sent


class _Server(HTTPServer):
    """Answers each path with its queued faults first, then with the real body."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.faults: dict[str, list[int]] = {PINS: [], LOCK: []}
        self.asked: list[str] = []

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.server_port}{path}"


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_GET(self) -> None:
        self.server.asked.append(self.path)
        queue = self.server.faults[self.path]
        status = queue.pop(0) if queue else 200
        if status == DROPPED:
            return
        body = BODY[self.path].encode()
        self.send_response(200 if status == CUT else status)
        self.send_header("Content-Length", str(len(body) + (10 if status == CUT else 0)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        """Keep the test output quiet."""


@pytest.fixture
def server() -> Iterator[_Server]:
    with _Server() as running:
        thread = threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        yield running
        running.shutdown()
        thread.join()


def _download(server: _Server, dest: Path) -> tuple[int, list[str], str]:
    """Run the first Python step of the script, the way it calls it."""
    step = re.search(r'^"\$PYTHON" - "\$CORE_PINS_URL"[^\n]*<<\'PY\'\n(.*?)^PY$', SCRIPT, re.M | re.S)
    assert step is not None
    result = subprocess.run(  # noqa: S603 -- the script's own step under this interpreter
        [sys.executable, "-", server.url(PINS), str(dest), server.url(LOCK), "bandit", "pip-audit"],
        input=_PRELUDE + step.group(1),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    waits = [line for line in result.stdout.splitlines() if line.startswith("wait ")]
    return result.returncode, waits, result.stderr


@pytest.mark.parametrize("path", [PINS, LOCK])
@pytest.mark.parametrize("fault", [503, 500, 429, DROPPED, CUT])
def test_a_passing_fault_is_tried_again(server: _Server, tmp_path: Path, path: str, fault: int) -> None:
    server.faults[path] = [fault]
    code, waits, error = _download(server, tmp_path / "pins")
    assert (code, waits) == (0, ["wait 2"]), error
    assert (tmp_path / "pins").read_text(encoding="utf-8") == INSTALLED
    assert server.asked.count(path) == 2


@pytest.mark.parametrize("path", [PINS, LOCK])
def test_a_lasting_fault_fails_after_four_attempts(server: _Server, tmp_path: Path, path: str) -> None:
    server.faults[path] = [503] * 9
    code, waits, error = _download(server, tmp_path / "pins")
    assert (code, waits) == (1, ["wait 2", "wait 5", "wait 10"])
    assert server.asked.count(path) == 4
    assert error.splitlines()[-1].startswith(f"install_locked: cannot download {server.url(path)}: ")
    assert "503" in error.splitlines()[-1]
    assert not (tmp_path / "pins").exists()


@pytest.mark.parametrize("path", [PINS, LOCK])
@pytest.mark.parametrize("status", [404, 403])
def test_a_definite_refusal_is_not_tried_again(server: _Server, tmp_path: Path, path: str, status: int) -> None:
    server.faults[path] = [status]
    code, waits, error = _download(server, tmp_path / "pins")
    assert (code, waits) == (1, [])
    assert server.asked.count(path) == 1
    assert str(status) in error
    assert not (tmp_path / "pins").exists()


def test_every_download_of_the_script_is_the_retried_one() -> None:
    assert SCRIPT.count("urlopen(") == 1
