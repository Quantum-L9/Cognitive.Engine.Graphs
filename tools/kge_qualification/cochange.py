"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [kge, qualification, evaluation, engineering, git]
owner: engine-team
status: active
--- /L9_META ---

E7 fixture adapter: a file co-change dataset derived read-only from git history.

Implements ``fixture_adapter_spec`` of
docs/kge-audit/deep-audit/qualification-readiness/engineering_qualification_plan.yaml.
Each non-merge commit that touches between 2 and ``max_files`` files yields
``(file_a, CHANGES_WITH, file_b)`` for every ordered pair of files it touches,
at ``t`` = the commit's committer time. That time is when the change was
recorded in the repository, so it is a source-of-record event time, not a
graph write time (NF-08).

Commits touching more than ``max_files`` files (bulk reformatting, generated
output, vendoring) are dropped and counted: they assert no co-change signal and
would dominate the pair count. Paths matching ``exclude`` are dropped before
pairing. Entities are ``<repo>:<path>`` so several repositories can share one
graph without colliding paths.

The adapter only reads: it runs ``git log`` against a ref and never writes to
the repository. Three cutoffs, as the plan asks, are three datasets, one per
call with a different ``train_fraction``.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise, permutations
from pathlib import Path

from tools.kge_qualification.dataset import Dataset
from tools.kge_qualification.splits import RelationDomain, TimedTriple
from tools.path_policy import resolve_root, resolve_under_root

RELATION = "CHANGES_WITH"
ENTITY_TYPE = "File"
DEFAULT_EXCLUDE = (
    "dist/*",
    "*.lock",
    "package-lock.json",
    "uv.lock",
    "*.min.js",
    "*.map",
)
_COMMIT_MARK = "\x1e"
_LOG_FORMAT = f"--format={_COMMIT_MARK}%ct"


@dataclass(frozen=True)
class Commit:
    t: int
    files: tuple[str, ...]


@dataclass(frozen=True)
class ExportStats:
    commits: int
    commits_used: int
    commits_bulk_dropped: int
    commits_single_file: int
    files_excluded: int


def read_commits(repo: Path, ref: str) -> list[Commit]:
    """Non-merge commits reachable from ``ref``, oldest first. Read-only.

    ``ref`` goes to git on stdin, never in its argument list, and an option-shaped
    ref is refused: ``git log --output=<file>`` would overwrite a file.
    """
    if not ref or ref.startswith("-") or any(ch.isspace() for ch in ref):
        msg = f"ref must be one git revision, got {ref!r}"
        raise ValueError(msg)
    out = subprocess.run(
        ["git", "-C", str(repo), "log", "--stdin", "--no-merges", "--reverse", _LOG_FORMAT, "--name-only"],
        input=f"{ref}\n",
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    commits: list[Commit] = []
    for block in out.split(_COMMIT_MARK)[1:]:
        lines = [ln for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        commits.append(Commit(int(lines[0]), tuple(dict.fromkeys(lines[1:]))))
    return commits


def build_events(
    repos: Sequence[tuple[str, Sequence[Commit]]],
    *,
    max_files: int,
    exclude: Sequence[str],
) -> tuple[list[TimedTriple], ExportStats]:
    if max_files < 2:  # a pair needs two files
        msg = f"max_files must be at least 2, got {max_files}"
        raise ValueError(msg)
    events: list[TimedTriple] = []
    total = used = bulk = single = excluded = 0
    for name, commits in repos:
        for c in commits:
            total += 1
            kept = [f for f in c.files if not any(fnmatch.fnmatch(f, p) for p in exclude)]
            excluded += len(c.files) - len(kept)
            if len(kept) > max_files:
                bulk += 1
                continue
            if len(kept) < 2:
                single += 1
                continue
            used += 1
            ents = sorted(f"{name}:{f}" for f in kept)
            events.extend(TimedTriple(a, RELATION, b, c.t) for a, b in permutations(ents, 2))
    events.sort(key=lambda e: (e.t, e.head, e.tail))
    return events, ExportStats(total, used, bulk, single, excluded)


def cutoffs(events: Sequence[TimedTriple], train_fraction: float, valid_fraction: float) -> tuple[int, int]:
    """Event-time cutoffs at the given fractions of the distinct commit times."""
    valid_end = train_fraction + valid_fraction
    if not all(low < high for low, high in pairwise((0.0, train_fraction, valid_end, 1.0))):  # NaN is refused too
        msg = f"need 0 < train_fraction < train_fraction + valid_fraction < 1, got {train_fraction}, {valid_fraction}"
        raise ValueError(msg)
    times = sorted({e.t for e in events})
    if len(times) < 3:  # train, valid and test each need a time
        msg = f"need at least 3 distinct commit times, got {len(times)}"
        raise ValueError(msg)
    i = max(0, min(len(times) - 3, int(len(times) * train_fraction) - 1))
    j = max(i + 1, min(len(times) - 2, int(len(times) * valid_end) - 1))
    return times[i], times[j]


def to_dataset(events: Sequence[TimedTriple], *, name: str, train_fraction: float, valid_fraction: float) -> Dataset:
    train_cutoff, valid_cutoff = cutoffs(events, train_fraction, valid_fraction)
    ents = {x for e in events for x in (e.head, e.tail)}
    return Dataset(
        name=name,
        events=tuple(events),
        entity_type=dict.fromkeys(sorted(ents), ENTITY_TYPE),
        domains={RELATION: RelationDomain(ENTITY_TYPE, ENTITY_TYPE)},
        train_cutoff=train_cutoff,
        valid_cutoff=valid_cutoff,
        target_relation=RELATION,
    )


def _repo_arg(raw: str) -> tuple[str, Path]:
    name, sep, path = raw.partition("=")
    if not sep or not name or not path:
        msg = f"--repo expects NAME=PATH, got {raw!r}"
        raise argparse.ArgumentTypeError(msg)
    return name, Path(path)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[1] if __doc__ else None)
    ap.add_argument("--repo", type=_repo_arg, action="append", required=True, help="NAME=PATH (repeatable)")
    ap.add_argument("--ref", default="origin/main")
    ap.add_argument("--max-files", type=int, default=20)
    ap.add_argument("--exclude", nargs="*", default=list(DEFAULT_EXCLUDE))
    ap.add_argument("--train-fraction", type=float, default=0.7)
    ap.add_argument("--valid-fraction", type=float, default=0.1)
    ap.add_argument("--out", required=True)
    ap.add_argument("--root", default=".", help="Allowed root for --out (default: current directory)")
    args = ap.parse_args(argv)
    try:
        out = resolve_under_root(args.out, resolve_root(args.root), option="--out")
        repos = [(name, read_commits(path, args.ref)) for name, path in args.repo]
        events, stats = build_events(repos, max_files=args.max_files, exclude=args.exclude)
        names = "+".join(name for name, _ in args.repo)
        ds = to_dataset(
            events,
            name=f"cochange:{names}@{args.ref}:train{args.train_fraction}",
            train_fraction=args.train_fraction,
            valid_fraction=args.valid_fraction,
        )
    except (ValueError, subprocess.CalledProcessError) as exc:
        sys.stderr.write(f"cochange: {exc}\n")
        return 2
    out.write_text(json.dumps(ds.to_json(), sort_keys=True) + "\n", encoding="utf-8")
    sys.stderr.write(json.dumps({"digest": ds.digest, "events": len(events), **stats.__dict__}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
