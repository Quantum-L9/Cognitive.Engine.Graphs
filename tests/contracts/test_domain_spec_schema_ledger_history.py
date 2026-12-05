"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tests]
tags: [tests, contracts, domain-spec, schema-version]
owner: engine-team
status: active
--- /L9_META ---

``DOMAIN_SPEC_SCHEMA_LEDGER`` is append-only, checked against git (#400 WS-B, B2).

The ledger at this tree is compared with the ledger published at the merge base
with ``main``, read through ``git show``. A published version whose digest
changed, that was removed or that moved fails; appending a new entry passes.

Finding the merge base, in order:

1. ``git merge-base HEAD origin/main`` when ``origin/main`` exists (a developer
   clone, ``actions/checkout``).
2. The first parent of HEAD when CI checked out a pull_request or merge_group
   merge commit (Core fetches that commit at depth 2, so its base parent is
   local but no ``origin/main`` ref exists).
3. An explicit ``git fetch origin main``, then ``git merge-base HEAD FETCH_HEAD``.

When none of these yields a base, the test fails and says why. It never skips:
an unverifiable history is not a passing one.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from engine.config.domain_spec_schema_version import DOMAIN_SPEC_SCHEMA_LEDGER
from tools import export_domain_spec_schema as exporter

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
_MERGE_EVENTS = frozenset({"pull_request", "pull_request_target", "merge_group"})
_FETCH_DEPTH = "200"


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git")
    if git is None:
        raise pytest.fail.Exception("git is not on PATH: the published ledger cannot be read")
    return subprocess.run(  # noqa: S603 -- resolved git binary; arguments are fixed by this module
        [git, *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False, timeout=120
    )


def _merge_base_with(ref: str) -> str | None:
    result = _git("merge-base", "HEAD", ref)
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def resolve_base() -> tuple[str, str]:
    """Return ``(commit, how)`` for the merge base with main, or fail the test naming every attempt."""
    attempts: list[str] = []
    if _git("rev-parse", "--is-inside-work-tree").returncode != 0:
        raise pytest.fail.Exception(f"{REPO_ROOT} is not a git work tree: the published ledger cannot be read")

    if _git("rev-parse", "--verify", "--quiet", "origin/main^{commit}").returncode == 0:
        base = _merge_base_with("origin/main")
        if base:
            return base, "merge-base HEAD origin/main"
        attempts.append("origin/main exists but has no merge base with HEAD (shallow history)")
    else:
        attempts.append("no origin/main ref")

    parents = _git("rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    if os.environ.get("GITHUB_EVENT_NAME") in _MERGE_EVENTS and len(parents) == 3:
        return parents[1], f"first parent of the {os.environ['GITHUB_EVENT_NAME']} merge commit"
    attempts.append(f"HEAD is not a CI merge commit (event={os.environ.get('GITHUB_EVENT_NAME')!r})")

    fetch = _git("fetch", "--no-tags", f"--depth={_FETCH_DEPTH}", "origin", "main")
    if fetch.returncode == 0:
        base = _merge_base_with("FETCH_HEAD")
        if base:
            return base, f"merge-base HEAD FETCH_HEAD (fetched origin main, depth {_FETCH_DEPTH})"
        attempts.append(f"fetched origin main at depth {_FETCH_DEPTH}, but it shares no commit with HEAD")
    else:
        attempts.append(f"git fetch origin main failed: {fetch.stderr.strip() or fetch.returncode}")

    raise pytest.fail.Exception(
        "Cannot find the merge base with main, so the published DOMAIN_SPEC_SCHEMA_LEDGER cannot be checked. "
        "Fetch main (git fetch origin main) or deepen the clone. Tried: " + "; ".join(attempts)
    )


def published_ledger(base: str) -> dict[str, str]:
    """Return the ledger at *base*; ``{}`` when the version module or its ledger did not exist yet."""
    spec = f"{base}:{exporter.LEDGER_RELPATH}"
    if _git("cat-file", "-e", spec).returncode != 0:
        if _git("cat-file", "-e", f"{base}^{{commit}}").returncode != 0:
            raise pytest.fail.Exception(f"merge base {base} is not a local commit")
        return {}
    shown = _git("show", spec)
    if shown.returncode != 0:
        raise pytest.fail.Exception(f"git show {spec} failed: {shown.stderr.strip()}")
    return exporter.parse_ledger_source(shown.stdout)


def test_published_ledger_entries_are_unchanged() -> None:
    base, how = resolve_base()
    published = published_ledger(base)
    defects = exporter.ledger_history_defects(published, DOMAIN_SPEC_SCHEMA_LEDGER)
    assert defects == [], (
        f"DOMAIN_SPEC_SCHEMA_LEDGER is append-only (base {base[:12]}, {how}): "
        + "; ".join(defects)
        + ". Restore the published entries and append a new version instead."
    )


def test_the_current_ledger_parses_from_its_own_source() -> None:
    source = (REPO_ROOT / exporter.LEDGER_RELPATH).read_text(encoding="utf-8")
    assert exporter.parse_ledger_source(source) == dict(DOMAIN_SPEC_SCHEMA_LEDGER)


@pytest.mark.parametrize(
    ("current", "fragment"),
    [
        ({"1.0.0": "sha256:x", "1.1.0": "sha256:b"}, "published ledger entry 1.0.0 changed: sha256:a -> sha256:x"),
        ({"1.1.0": "sha256:b"}, "published ledger entry 1.0.0 -> sha256:a was removed"),
        ({"1.0.0": "sha256:a"}, "published ledger entry 1.1.0 -> sha256:b was removed"),
        ({"1.1.0": "sha256:b", "1.0.0": "sha256:a"}, "published ledger entries were reordered"),
    ],
)
def test_editing_a_published_entry_is_refused(current: dict[str, str], fragment: str) -> None:
    published = {"1.0.0": "sha256:a", "1.1.0": "sha256:b"}
    defects = exporter.ledger_history_defects(published, current)
    assert any(fragment in defect for defect in defects), defects


@pytest.mark.parametrize("published", [{}, {"1.0.0": "sha256:a"}, {"1.0.0": "sha256:a", "1.1.0": "sha256:b"}])
def test_appending_is_admitted(published: dict[str, str]) -> None:
    current = {"1.0.0": "sha256:a", "1.1.0": "sha256:b", "2.0.0": "sha256:c"}
    assert exporter.ledger_history_defects(published, current) == []


def test_module_before_the_ledger_parses_as_empty() -> None:
    assert exporter.parse_ledger_source('DOMAIN_SPEC_SCHEMA_VERSION = "1.6.0"\n') == {}


@pytest.mark.parametrize(
    "source",
    [
        "DOMAIN_SPEC_SCHEMA_LEDGER = MappingProxyType(_ENTRIES)\n",
        'DOMAIN_SPEC_SCHEMA_LEDGER = {"1.0.0": 1}\n',
        'DOMAIN_SPEC_SCHEMA_LEDGER = ["1.0.0"]\n',
    ],
)
def test_unreadable_ledger_is_an_error_never_empty(source: str) -> None:
    with pytest.raises(ValueError, match="DOMAIN_SPEC_SCHEMA_LEDGER"):
        exporter.parse_ledger_source(source)


def test_plain_dict_and_proxy_literals_both_parse() -> None:
    entry = '{"1.0.0": "sha256:a"}'
    assert exporter.parse_ledger_source(f"DOMAIN_SPEC_SCHEMA_LEDGER = {entry}\n") == {"1.0.0": "sha256:a"}
    proxied = f"DOMAIN_SPEC_SCHEMA_LEDGER: Mapping[str, str] = MappingProxyType({entry})\n"
    assert exporter.parse_ledger_source(proxied) == {"1.0.0": "sha256:a"}


def test_missing_merge_base_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: str) -> subprocess.CompletedProcess[str]:
        code = 0 if args[:2] == ("rev-parse", "--is-inside-work-tree") else 1
        return subprocess.CompletedProcess(["git", *args], code, stdout="", stderr="shallow")

    monkeypatch.setattr(f"{__name__}._git", refuse)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    with pytest.raises(pytest.fail.Exception, match="Cannot find the merge base with main"):
        resolve_base()


def test_ci_merge_commit_uses_its_first_parent(monkeypatch: pytest.MonkeyPatch) -> None:
    def ci_checkout(*args: str) -> subprocess.CompletedProcess[str]:
        if args[:2] == ("rev-parse", "--is-inside-work-tree"):
            return subprocess.CompletedProcess(["git", *args], 0, stdout="true\n", stderr="")
        if args[:2] == ("rev-list", "--parents"):
            return subprocess.CompletedProcess(["git", *args], 0, stdout="merge base head\n", stderr="")
        return subprocess.CompletedProcess(["git", *args], 1, stdout="", stderr="")

    monkeypatch.setattr(f"{__name__}._git", ci_checkout)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    assert resolve_base() == ("base", "first parent of the pull_request merge commit")
