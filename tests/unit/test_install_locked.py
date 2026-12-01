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

tools/deps/install_locked.sh keeps the uv it installs alive across ``uv sync``.

``uv sync`` removes and recreates a project virtual environment whose
interpreter does not satisfy ``requires-python``. On a host whose ``python3`` is
not the pinned minor (3.13 against ``>=3.12,<3.13``), ``make setup`` created
``.venv`` with that ``python3``, installed uv into it, and ``uv sync`` then
replaced the environment and the uv inside it: the Core-tools step failed with
``.venv/bin/python: No module named uv``. CI runners use 3.12, so CI never saw it.

The script now recreates a mismatched virtual environment with the interpreter
uv resolves from the project's pin before syncing, and puts uv back into it.
These tests run the real script against stub interpreters (no network, no
installs) and check the order of what it asks them to do.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from tests.contracts._constants import REPO_ROOT

pytestmark = pytest.mark.unit

SCRIPT = REPO_ROOT / "tools" / "deps" / "install_locked.sh"
PIN = "3.12"

# A stand-in for both the venv interpreter and the uv it runs. State lives in
# the environment directory: ``version`` (the interpreter minor),
# ``pip-present`` (whether ``-m pip`` resolves) and ``uv-installed`` (whether
# ``-m uv`` resolves). It simulates the uv behaviour that matters here: ``uv
# sync`` against an environment whose minor is not the pin recreates it, which
# loses the uv and the pip inside it.
_VENV_PYTHON = """#!/usr/bin/env bash
ENV="$(cd "$(dirname "$0")/.." && pwd)"
echo "$*" >> "$ENV/calls.log"
case "$1" in
  -c)
    # with a pyproject path and a version: the requires-python check
    if [[ $# -ge 4 ]]; then [[ "$4" == "$PIN"* ]]; exit; fi
    # uv's own locator: the uv executable beside this interpreter
    if [[ "$2" == *find_uv_bin* ]]; then printf '%s' "$ENV/bin/uv"; exit; fi
    cat "$ENV/version"
    ;;
  -m)
    case "$2" in
      ensurepip) touch "$ENV/pip-present" ;;
      pip)
        [[ -f "$ENV/pip-present" ]] || { echo "No module named pip" >&2; exit 1; }
        [[ "$3" != install ]] || touch "$ENV/uv-installed"
        ;;
      uv)
        [[ -f "$ENV/uv-installed" ]] || { echo "No module named uv" >&2; exit 1; }
        case "$3" in
          python) [[ -z "${FIND_FAILS:-}" ]] || { echo "No interpreter found" >&2; exit 2; }; echo "$PINNED_PYTHON" ;;
          venv)
            dest="${@: -1}"
            mkdir -p "$dest/bin"
            [[ "$dest/bin/python" -ef "$0" ]] || cp "$0" "$dest/bin/python"
            rm -f "$dest/uv-installed" "$dest/pip-present"; echo "$PIN" > "$dest/version"
            ;;
          sync) [[ "$(cat "$ENV/version")" == "$PIN" ]] || { rm -f "$ENV/uv-installed" "$ENV/pip-present"; echo "$PIN" > "$ENV/version"; } ;;
        esac
        ;;
    esac
    ;;
esac
"""

# The uv executable: hands every call to the stub interpreter as ``-m uv``, so one log
# records both spellings.
_UV = """#!/usr/bin/env bash
exec "$(dirname "$0")/python" -m uv "$@"
"""

_PINNED_PYTHON = """#!/usr/bin/env bash
echo "$PIN"
"""


def _executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _run(
    tmp_path: Path,
    env_minor: str,
    *,
    virtual: bool = True,
    pip: bool = True,
    find_fails: bool = False,
    files: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    env_dir = tmp_path / "venv"
    _executable(env_dir / "bin" / "python", _VENV_PYTHON)
    _executable(env_dir / "bin" / "uv", _UV)
    (env_dir / "version").write_text(f"{env_minor}\n", encoding="utf-8")
    if pip:
        (env_dir / "pip-present").touch()
    for relative, content in (files or {}).items():
        (env_dir / relative).parent.mkdir(parents=True, exist_ok=True)
        (env_dir / relative).write_text(content, encoding="utf-8")
    if virtual:
        (env_dir / "pyvenv.cfg").write_text("home = /stub\n", encoding="utf-8")
    pinned = tmp_path / "pinned" / "bin" / "python"
    _executable(pinned, _PINNED_PYTHON)

    environ = {
        **os.environ,
        "PIN": PIN,
        "PINNED_PYTHON": str(pinned),
        "PYTHON": str(env_dir / "bin" / "python"),
        "UV_PROJECT_ENVIRONMENT": str(env_dir),
    }
    if find_fails:
        environ["FIND_FAILS"] = "1"
    bash = shutil.which("bash")
    assert bash, "the installer is a bash script"
    # `tools` exits right after `uv sync`, before any Core-tools download.
    result = subprocess.run(  # noqa: S603 - fixed script path, test-owned stubs
        [bash, str(SCRIPT), "tools"], env=environ, capture_output=True, text=True, check=False
    )
    calls = (env_dir / "calls.log").read_text(encoding="utf-8").splitlines()
    return result, calls


def _index(calls: list[str], prefix: str) -> int:
    return next(i for i, c in enumerate(calls) if c.startswith(prefix))


def test_wrong_minor_venv_is_recreated_with_the_pin_before_sync(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, "3.13")

    assert result.returncode == 0, result.stderr
    assert "runs Python 3.13, outside the project's requires-python" in result.stderr
    find = _index(calls, "-m uv python find --project")
    assert "--system" in calls[find]
    recreate = _index(calls, "-m uv venv --allow-existing --python")
    assert "--seed" not in calls[recreate], "pip comes from ensurepip, not an unpinned seed download"
    sync = _index(calls, "-m uv sync")
    reinstall = [i for i, c in enumerate(calls) if c.startswith("-m pip install") and "--require-hashes" in c]
    assert find < recreate < sync
    assert len(reinstall) == 2, "uv is installed once up front and once into the recreated environment"
    assert recreate < _index(calls[recreate:], "-m ensurepip") + recreate < reinstall[1] < sync
    # The uv later steps run survives the sync.
    assert (tmp_path / "venv" / "uv-installed").exists()


def test_pinned_minor_venv_is_left_alone(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, PIN)

    assert result.returncode == 0, result.stderr
    assert not any(c.startswith(("-m uv python find", "-m uv venv", "-m ensurepip")) for c in calls)
    assert sum(c.startswith("-m pip install") for c in calls) == 1
    assert (tmp_path / "venv" / "uv-installed").exists()


def test_non_virtual_environment_is_never_recreated(tmp_path: Path) -> None:
    """A system prefix (e.g. a runner's Python) is not a venv uv sync would replace."""
    result, calls = _run(tmp_path, "3.13", virtual=False)

    assert result.returncode == 0, result.stderr
    assert not any(c.startswith(("-m uv python find", "-m uv venv")) for c in calls)


def test_pipless_venv_left_by_an_earlier_failed_setup_gets_pip_back(tmp_path: Path) -> None:
    """The .venv the old failure left behind was created by uv sync and has no pip."""
    result, calls = _run(tmp_path, PIN, pip=False)

    assert result.returncode == 0, result.stderr
    ensurepip = _index(calls, "-m ensurepip")
    bootstrap = _index(calls, "-m pip install")
    assert ensurepip < bootstrap < _index(calls, "-m uv sync")
    assert (tmp_path / "venv" / "uv-installed").exists()


def test_satisfying_venv_needs_no_interpreter_discovery(tmp_path: Path) -> None:
    """An environment already on the pin syncs even when no system interpreter matches it.

    Discovery (``uv python find --system``) runs only to replace an environment; a
    compatible one built from an interpreter outside PATH must not fail on it.
    """
    result, calls = _run(tmp_path, PIN, find_fails=True)

    assert result.returncode == 0, result.stderr
    assert not any(c.startswith("-m uv python find") for c in calls)
    assert any(c.startswith("-m uv sync") for c in calls)


def test_unusable_venv_interpreter_is_rebuilt_not_fatal(tmp_path: Path) -> None:
    """A rebuild interrupted earlier can leave pyvenv.cfg beside an interpreter that cannot run."""
    env_dir = tmp_path / "venv"
    _executable(env_dir / "bin" / "python", _VENV_PYTHON)
    _executable(env_dir / "bin" / "uv", _UV)
    _executable(tmp_path / "pinned" / "bin" / "python", _PINNED_PYTHON)
    (env_dir / "pyvenv.cfg").write_text("home = /stub\n", encoding="utf-8")
    (env_dir / "pip-present").touch()
    (env_dir / "version").write_text("3.12\n", encoding="utf-8")
    broken = tmp_path / "broken-env"
    _executable(broken / "bin" / "python", "#!/usr/bin/env bash\nexit 127\n")
    (broken / "pyvenv.cfg").write_text("home = /stub\n", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash
    environ = {
        **os.environ,
        "PIN": PIN,
        "PINNED_PYTHON": str(tmp_path / "pinned" / "bin" / "python"),
        "PYTHON": str(env_dir / "bin" / "python"),
        "UV_PROJECT_ENVIRONMENT": str(broken),
    }
    result = subprocess.run(  # noqa: S603 - fixed script path, test-owned stubs
        [bash, str(SCRIPT), "tools"], env=environ, capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr
    assert "runs Python unusable" in result.stderr
    calls = (env_dir / "calls.log").read_text(encoding="utf-8").splitlines()
    recreate = _index(calls, "-m uv venv --allow-existing --python")
    assert recreate < _index(calls, "-m uv sync")
    assert calls[recreate].endswith(str(broken)), "the requested target is rebuilt, not the bootstrap environment"
    # The broken target now has a working interpreter on the pin.
    probe = subprocess.run(  # noqa: S603 - test-owned stub
        [str(broken / "bin" / "python"), "-c", "version"], capture_output=True, text=True, check=False
    )
    assert probe.returncode == 0
    assert probe.stdout.strip() == PIN


# ── Repo.mk repo-setup: repairing an interpreter that cannot start ──────────


def _repo_setup_repair_script(venv: Path) -> str:
    """The repo-setup commands that run before install_locked.sh, as make renders them."""
    make = shutil.which("make")
    assert make, "repo-setup is a make recipe"
    rendered = subprocess.run(  # noqa: S603 - fixed make target, test-owned VENV
        [make, "-n", "--no-print-directory", "repo-setup", f"VENV={venv}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    before_install, marker, _ = rendered.partition("UV_PROJECT_ENVIRONMENT=")
    assert marker, rendered
    return before_install


def test_repo_setup_repair_keeps_unrelated_files_and_earlier_backups(tmp_path: Path) -> None:
    """A broken interpreter is moved aside under a new name: nothing is deleted or overwritten."""
    venv = tmp_path / "venv"
    broken = "#!/bin/sh\nexit 127\n"
    _executable(venv / "bin" / "python", broken)
    _executable(venv / "bin" / "python3", broken)
    (venv / "pyvenv.cfg").write_text("home = /nowhere\n", encoding="utf-8")
    (venv / "keep.txt").write_text("unrelated\n", encoding="utf-8")
    earlier = venv / "bin" / "python.unusable"
    earlier.write_text("an earlier backup\n", encoding="utf-8")
    (venv / "bin" / "activate").write_text("custom activate\n", encoding="utf-8")
    (venv / ".gitignore").write_text("custom ignore\n", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash

    result = subprocess.run(  # noqa: S603 - script rendered from the repository's own recipe
        [bash, "-c", _repo_setup_repair_script(venv)], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr
    assert (venv / "keep.txt").read_text(encoding="utf-8") == "unrelated\n"
    assert earlier.read_text(encoding="utf-8") == "an earlier backup\n", "an earlier backup is never overwritten"
    moved = sorted(p.name for p in (venv / "bin").glob("python.unusable-*"))
    assert len(moved) == 1, moved
    assert (venv / "bin" / moved[0]).read_text(encoding="utf-8") == broken
    for name, content in (("bin/activate", "custom activate\n"), (".gitignore", "custom ignore\n")):
        backups = list(venv.glob(f"{name}.unusable-*"))
        assert len(backups) == 1, (name, backups)
        assert backups[0].read_text(encoding="utf-8") == content, f"{name} was overwritten"
    assert not list((venv / "bin").glob("pip*")), "the repair creates no pip; install_locked.sh restores it"
    probe = subprocess.run(  # noqa: S603 - the interpreter repo-setup just created
        [str(venv / "bin" / "python"), "-c", "import sys; sys.exit(0)"], capture_output=True, text=True, check=False
    )
    assert probe.returncode == 0, probe.stderr


def test_rebuild_moves_files_it_would_write_aside_and_keeps_others(tmp_path: Path) -> None:
    """uv venv --allow-existing rewrites pyvenv.cfg, .gitignore and activation scripts: they are kept aside."""
    files = {"bin/activate": "custom activate\n", ".gitignore": "custom ignore\n", "keep.txt": "unrelated\n"}
    result, _ = _run(tmp_path, "3.13", files=files)

    assert result.returncode == 0, result.stderr
    env_dir = tmp_path / "venv"
    assert (env_dir / "keep.txt").read_text(encoding="utf-8") == "unrelated\n"
    for name, content in (("bin/activate", "custom activate\n"), (".gitignore", "custom ignore\n")):
        backups = list(env_dir.glob(f"{name}.unusable-*"))
        assert len(backups) == 1, (name, backups)
        assert backups[0].read_text(encoding="utf-8") == content
    assert len(list(env_dir.glob("pyvenv.cfg.unusable-*"))) == 1


def test_wrong_minor_checkout_is_never_rebuilt_in_place(tmp_path: Path) -> None:
    """A target that is a git checkout would get uv's '*' .gitignore: refuse instead."""
    result, calls = _run(tmp_path, "3.13", files={".git/HEAD": "ref: refs/heads/main\n"})

    assert result.returncode != 0
    assert "is a checkout" in result.stderr
    assert not any(c.startswith("-m uv venv") for c in calls)


def test_repo_setup_never_rebuilds_a_checkout(tmp_path: Path) -> None:
    """A VENV holding .git is the checkout: repairing it in place would rewrite its files."""
    venv = tmp_path / "checkout"
    _executable(venv / "bin" / "python", "#!/bin/sh\nexit 127\n")
    (venv / "pyvenv.cfg").write_text("home = /nowhere\n", encoding="utf-8")
    (venv / ".git").mkdir()
    bash = shutil.which("bash")
    assert bash

    result = subprocess.run(  # noqa: S603 - script rendered from the repository's own recipe
        [bash, "-c", _repo_setup_repair_script(venv)], capture_output=True, text=True, check=False
    )

    assert result.returncode != 0
    assert "set it up by hand" in result.stderr
    assert not list((venv / "bin").glob("*.unusable-*")), "nothing is moved in a checkout"


def test_repo_setup_creating_into_a_non_venv_directory_keeps_its_files(tmp_path: Path) -> None:
    """No pyvenv.cfg is not a licence to overwrite: venv would rewrite bin/activate and .gitignore."""
    target = tmp_path / "plain"
    (target / "bin").mkdir(parents=True)
    (target / "bin" / "activate").write_text("custom activate\n", encoding="utf-8")
    (target / ".gitignore").write_text("custom ignore\n", encoding="utf-8")
    (target / "keep.txt").write_text("unrelated\n", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash

    result = subprocess.run(  # noqa: S603 - script rendered from the repository's own recipe
        [bash, "-c", _repo_setup_repair_script(target)], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr
    assert (target / "keep.txt").read_text(encoding="utf-8") == "unrelated\n"
    for name, content in (("bin/activate", "custom activate\n"), (".gitignore", "custom ignore\n")):
        backups = list(target.glob(f"{name}.unusable-*"))
        assert len(backups) == 1, (name, backups)
        assert backups[0].read_text(encoding="utf-8") == content, f"{name} was overwritten"
    probe = subprocess.run(  # noqa: S603 - the interpreter repo-setup just created
        [str(target / "bin" / "python"), "-c", "import sys; sys.exit(0)"], capture_output=True, text=True, check=False
    )
    assert probe.returncode == 0, probe.stderr


def test_backup_skip_looks_at_the_file_name_not_the_path(tmp_path: Path) -> None:
    """A '.unusable' anywhere in VENV's own path must not stop repo-setup's set-aside."""
    target = tmp_path / "project.unusable" / "venv"
    (target / "bin").mkdir(parents=True)
    (target / "bin" / "activate").write_text("custom activate\n", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash

    result = subprocess.run(  # noqa: S603 - script rendered from the repository's own recipe
        [bash, "-c", _repo_setup_repair_script(target)], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr
    backups = list((target / "bin").glob("activate.unusable-*"))
    assert len(backups) == 1, backups
    assert backups[0].read_text(encoding="utf-8") == "custom activate\n"


def test_installer_backup_skip_looks_at_the_file_name_not_the_path(tmp_path: Path) -> None:
    """The same for install_locked.sh's rebuild of a wrong-minor environment."""
    nested = tmp_path / "work.unusable"
    nested.mkdir()
    result, _ = _run(nested, "3.13", files={"bin/activate": "custom activate\n"})

    assert result.returncode == 0, result.stderr
    backups = list((nested / "venv" / "bin").glob("activate.unusable-*"))
    assert len(backups) == 1, backups
    assert backups[0].read_text(encoding="utf-8") == "custom activate\n"
