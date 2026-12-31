"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tests]
tags: [kge, qualification, evaluation, engineering, git]
owner: engine-team
status: active
--- /L9_META ---

E7 co-change adapter: git history becomes a leakage-checked timed dataset.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tools.kge_qualification import cochange
from tools.kge_qualification.dataset import from_json
from tools.kge_qualification.splits import TimedTriple, assert_no_leakage, chronological_split

pytestmark = pytest.mark.unit


def _git(repo: Path, *args: str, when: int | None = None) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid"}
    env |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    if when is not None:
        env |= {"GIT_AUTHOR_DATE": f"@{when} +0000", "GIT_COMMITTER_DATE": f"@{when} +0000"}
    _run(repo, *args, env=env)


def _run(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    argv = ["git", "-C", str(repo), *args]
    return subprocess.run(argv, check=True, capture_output=True, text=True, env=env).stdout  # noqa: S603 - fixed git argv on a temp repo


def _commit(repo: Path, files: list[str], when: int) -> None:
    for f in files:
        p = repo / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"{f}@{when}\n", encoding="utf-8")
    _git(repo, "add", "--", *files)
    _git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", f"c{when}", when=when)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _commit(r, ["a.py", "b.py"], 100)
    _commit(r, ["a.py"], 200)  # single file: no pair
    _commit(r, ["a.py", "c.py", "dist/x.js"], 300)  # dist excluded
    _commit(r, [f"bulk{i}.py" for i in range(5)], 400)  # bulk when max_files=4
    _commit(r, ["b.py", "c.py"], 500)
    return r


def test_read_commits_is_ordered_and_names_files(repo: Path) -> None:
    commits = cochange.read_commits(repo, "main")
    assert [c.t for c in commits] == [100, 200, 300, 400, 500]
    assert commits[0].files == ("a.py", "b.py")


def test_build_events_pairs_excludes_and_counts(repo: Path) -> None:
    commits = cochange.read_commits(repo, "main")
    events, stats = cochange.build_events([("r", commits)], max_files=4, exclude=cochange.DEFAULT_EXCLUDE)
    assert stats.commits == 5
    assert stats.commits_used == 3
    assert stats.commits_bulk_dropped == 1
    assert stats.commits_single_file == 1
    assert stats.files_excluded == 1
    assert TimedTriple("r:a.py", "CHANGES_WITH", "r:b.py", 100) in events
    assert TimedTriple("r:b.py", "CHANGES_WITH", "r:a.py", 100) in events
    assert not any("dist/" in e.head or "dist/" in e.tail for e in events)
    assert not any("bulk" in e.head for e in events)
    assert len(events) == 6  # three pairs, both directions
    assert [e.t for e in events] == sorted(e.t for e in events)


def test_dataset_round_trips_and_splits_without_leakage(repo: Path) -> None:
    events, _ = cochange.build_events(
        [("r", cochange.read_commits(repo, "main"))], max_files=4, exclude=cochange.DEFAULT_EXCLUDE
    )
    ds = cochange.to_dataset(events, name="t", train_fraction=0.4, valid_fraction=0.3)
    again = from_json(json.loads(json.dumps(ds.to_json())))
    assert again.digest == ds.digest
    assert ds.train_cutoff < ds.valid_cutoff
    split = chronological_split(ds.events, ds.train_cutoff, ds.valid_cutoff)
    assert_no_leakage(split, ds.events)


@pytest.mark.parametrize(
    ("train", "valid"), [(0.0, 0.1), (0.9, 0.2), (0.5, 0.0), (float("nan"), 0.1), (0.5, float("nan"))]
)
def test_cutoffs_refuse_bad_fractions(train: float, valid: float) -> None:
    ev = [TimedTriple("a", "CHANGES_WITH", "b", t) for t in range(10)]
    with pytest.raises(ValueError, match="train_fraction"):
        cochange.cutoffs(ev, train, valid)


def test_refuses_too_little_history_and_tiny_max_files() -> None:
    with pytest.raises(ValueError, match="3 distinct"):
        cochange.cutoffs([TimedTriple("a", "CHANGES_WITH", "b", 1)], 0.5, 0.2)
    with pytest.raises(ValueError, match="max_files"):
        cochange.build_events([], max_files=1, exclude=())


def test_cli_writes_dataset_and_never_mutates_repo(repo: Path, tmp_path: Path) -> None:
    head = _run(repo, "rev-parse", "HEAD")
    out = tmp_path / "ds.json"
    rc = cochange.main(
        [
            "--repo",
            f"r={repo}",
            "--ref",
            "main",
            "--max-files",
            "4",
            "--train-fraction",
            "0.4",
            "--valid-fraction",
            "0.3",
            "--root",
            str(tmp_path),
            "--out",
            str(out),
        ]
    )
    assert rc == 0
    assert from_json(json.loads(out.read_text(encoding="utf-8"))).target_relation == "CHANGES_WITH"
    assert _run(repo, "status", "--porcelain") == ""
    assert _run(repo, "rev-parse", "HEAD") == head


def test_cli_refuses_a_repo_argument_without_a_name(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        cochange.main(["--repo", "no-equals-sign", "--out", str(tmp_path / "x.json")])
    assert exc.value.code == 2


def test_cli_refuses_a_bad_ref(repo: Path, tmp_path: Path) -> None:
    assert (
        cochange.main(
            ["--repo", f"r={repo}", "--ref", "no-such-ref", "--root", str(tmp_path), "--out", str(tmp_path / "x.json")]
        )
        == 2
    )


def test_an_option_shaped_ref_never_reaches_git(repo: Path, tmp_path: Path) -> None:
    """``git log --output=<file>`` truncates <file>; as a ref it is refused before git runs."""
    victim = tmp_path / "victim.txt"
    victim.write_text("keep\n", encoding="utf-8")
    argv = ["--repo", f"r={repo}", f"--ref=--output={victim}", "--root", str(tmp_path), "--out", str(tmp_path / "x")]
    assert cochange.main(argv) == 2
    assert victim.read_text(encoding="utf-8") == "keep\n"


@pytest.mark.parametrize("ref", ["", "--all", "main\n--all", "main dev"])
def test_read_commits_takes_exactly_one_revision(repo: Path, ref: str) -> None:
    with pytest.raises(ValueError, match="one git revision"):
        cochange.read_commits(repo, ref)


def test_cli_refuses_an_output_outside_the_root(repo: Path, tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    root.mkdir()
    escaped = tmp_path / "x.json"
    argv = ["--repo", f"r={repo}", "--ref", "main", "--max-files", "4", "--root", str(root), "--out", str(escaped)]
    assert cochange.main(argv) == 2
    assert not escaped.exists()
