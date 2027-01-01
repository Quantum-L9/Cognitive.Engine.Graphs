"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, audit, ci, tenant-isolation, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, auditor's criterion for lane DIX-FAST (F-980-1).

Tenant separation is one of the three areas whose break must turn every pull request red. Both guards below stand in
``engine/handlers.py``, which so many tests reach that Core's limit of 20 files leaves out the ones that hold them. So a
file of ``.l9/pr-always-run.json`` must hold them. Each case switches one guard off and runs the listed files.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
TESTS_FAILED = 1  # pytest's exit code for "tests ran and some failed"
BREAKS = {
    "a tenant without a grant may write": (
        "import engine.handlers as handlers\nhandlers.check_action_permission = lambda *args, **kwargs: True\n"
    ),
    "a tenant may revoke another tenant's capability": (
        "from engine.auth.capabilities import CapabilityValidator\n"
        "CapabilityValidator.is_owned_by = lambda *args, **kwargs: True\n"
    ),
}


def _run(tmp_path: Path, guard_off: str) -> subprocess.CompletedProcess[str]:
    listed = json.loads((ROOT / ".l9/pr-always-run.json").read_text(encoding="utf-8"))["tests"]
    files = [path for path in listed if "engine.handlers" in (ROOT / path).read_text(encoding="utf-8")]
    assert files, "no listed file reaches engine/handlers.py"
    (tmp_path / "guard_off.py").write_text(guard_off, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), str(ROOT)])
    command = [sys.executable, "-m", "pytest", "-p", "guard_off", "-p", "no:cacheprovider", "-m", "unit", *files]
    return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, check=False, timeout=300)  # noqa: S603 - fixed command, listed repository files


def test_the_listed_files_pass_with_every_guard_on(tmp_path: Path) -> None:
    result = _run(tmp_path, "")
    assert result.returncode == 0, result.stdout[-2000:]


@pytest.mark.parametrize("name", BREAKS)
def test_a_tenant_guard_switched_off_turns_a_listed_file_red(tmp_path: Path, name: str) -> None:
    result = _run(tmp_path, BREAKS[name])
    assert result.returncode == TESTS_FAILED, f"every listed file stays green although {name}"
