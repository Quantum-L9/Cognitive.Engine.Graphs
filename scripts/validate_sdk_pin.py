#!/usr/bin/env python3
"""Fail closed unless Gate_SDK is pinned to the moving major tag.

Policy (CEG#266 / PR #263): constellation-node-sdk tracks ``Quantum-L9/Gate_SDK@v1``.
The manifest (pyproject.toml ``[tool.uv.sources]``) names the major tag. uv.lock
records that tag in the source URL query and the resolved commit in its fragment:
``git = "https://github.com/Quantum-L9/Gate_SDK.git?tag=v1#<commit>"``.

Gate_SDK owns what ``v1`` means (``contracts/RELEASE_IDENTITY_LEDGER.json``,
schema v2).

CEG-001 asked for an immutable SHA in the manifests instead. The release set
kept the moving tag and closed the finding the other way: the **lock** is the
identity every deployed image installs, so the lock is what this script
verifies, and the resolved commit is printed on PASS so a build log records
which SDK object was actually taken. ``Enrichment.Inference.Engine/scripts/
validate_sdk_pin.py`` enforces the same contract over that repo's
``requirements.lock``.

That left one trade-off documented as accepted: a build resolving the manifest
live takes whatever ``v1`` points at that minute, while a lock-driven build
takes the commit uv.lock records, and moving the tag without refreshing the lock
separates them. ``--verify-tag`` turns that accepted risk into a detected
failure — it resolves the channel at the canonical remote and compares. The
divergence is still a deliberate act, but it is no longer one this repository
has to notice by hand.

Modes
-----
default        Offline structural checks over the active surfaces.
--verify-tag   Resolves ``v1`` at the canonical remote and requires
               uv.lock's resolved commit to match. Fails closed when the remote
               cannot be resolved — a lock that cannot be checked has not been
               checked.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAJOR_TAG = "v1"
CANONICAL_REPO = "Quantum-L9/Gate_SDK"
CANONICAL_REMOTE = f"https://github.com/{CANONICAL_REPO}.git"
FORBIDDEN_FORK = "cryptoxdog/Gate_SDK"
SHA_RE = re.compile(r"\b[0-9a-f]{40}\b")
LOCK_FILE = "uv.lock"
# The constellation-node-sdk entry of uv.lock: its git source carries the
# requested tag in the query and the resolved commit in the fragment.
LOCK_REFERENCE_RE = re.compile(
    r'name = "constellation-node-sdk"\nversion = "[^"]*"\n'
    r'source = \{ git = "[^"?#]+\?tag=([^"#&]+)#([0-9a-f]{40})" \}'
)


def check_text(rel: str, text: str) -> list[str]:
    errors: list[str] = []
    if CANONICAL_REPO not in text:
        errors.append(f"{rel}: missing {CANONICAL_REPO}")
    if FORBIDDEN_FORK in text:
        errors.append(f"{rel}: {FORBIDDEN_FORK} remains")
    if rel == LOCK_FILE:
        errors.extend(_lock_pin_errors(rel, text))
    else:
        errors.extend(_manifest_pin_errors(rel, text))
    return errors


def _lock_pin_errors(rel: str, text: str) -> list[str]:
    errors: list[str] = []
    match = LOCK_REFERENCE_RE.search(text)
    if match is None:
        errors.append(f"{rel}: constellation-node-sdk source block missing")
        return errors
    reference, resolved = match.group(1), match.group(2)
    if reference != MAJOR_TAG:
        errors.append(f"{rel}: reference={reference!r} (want {MAJOR_TAG!r})")
    if not SHA_RE.fullmatch(resolved):
        errors.append(f"{rel}: resolved commit is not a SHA")
    return errors


def _manifest_pin_errors(rel: str, text: str) -> list[str]:
    errors: list[str] = []
    if MAJOR_TAG not in text:
        errors.append(f"{rel}: missing moving major tag {MAJOR_TAG}")
    if SHA_RE.search(text):
        errors.append(f"{rel}: immutable SHA pin leftover")
    return errors


def check_tree(root: Path) -> list[str]:
    errors: list[str] = []
    for rel in ("pyproject.toml", LOCK_FILE):
        path = root / rel
        if not path.exists():
            continue
        errors.extend(check_text(rel, path.read_text(encoding="utf-8")))
    return errors


def lock_resolution(text: str) -> str | None:
    """The concrete object uv.lock recorded for the moving tag."""
    match = LOCK_REFERENCE_RE.search(text)
    return match.group(2) if match else None


def safe_remote(remote: str) -> str:
    """Return a remote from a fixed set — never the caller's string.

    Passing argv as a list and never invoking a shell stops *command*
    injection, but not *argument* injection: ``git ls-remote
    --upload-pack=<cmd> <repo>`` runs ``<cmd>``, so a remote beginning with
    ``-`` is an execution vector on its own (SonarCloud
    pythonsecurity:S8705).

    The canonical remote is the contract, so it is matched by equality and the
    module constant is returned: what reaches git is provably not built from
    the argument. Anything else is a local fixture path used by the tests,
    which must be an existing git repository directory. The CLI deliberately
    exposes no --remote flag — an operator pointing this check at a
    non-canonical repository is exactly what the release-identity contract
    exists to prevent.
    """
    if remote == CANONICAL_REMOTE:
        return CANONICAL_REMOTE
    if not remote or remote.startswith("-"):
        msg = f"refusing Gate_SDK remote {remote!r}: a remote must not begin with '-'"
        raise ValueError(msg)
    candidate = Path(remote)
    if not candidate.is_dir():
        msg = f"refusing Gate_SDK remote {remote!r}: not canonical and not a local repository"
        raise ValueError(msg)
    return str(candidate.resolve(strict=True))


def resolve_remote_tag(remote: str, tag: str) -> str | None:
    """Resolve ``refs/tags/<tag>`` at *remote*, preferring the peeled object."""
    completed = subprocess.run(
        [
            "/usr/bin/git",
            "ls-remote",
            "--tags",
            "--end-of-options",
            safe_remote(remote),
            f"refs/tags/{tag}",
        ],
        check=False,
        text=True,
        capture_output=True,
    )
    if completed.returncode != 0:
        return None
    peeled: str | None = None
    direct: str | None = None
    for line in completed.stdout.splitlines():
        sha, _, name = line.partition("\t")
        if name == f"refs/tags/{tag}^{{}}":
            peeled = sha.strip()
        elif name == f"refs/tags/{tag}":
            direct = sha.strip()
    return peeled or direct


def resolved_commit(root: Path) -> str | None:
    """The commit uv.lock records for the major tag, for the PASS line."""
    path = root / LOCK_FILE
    if not path.exists():
        return None
    match = LOCK_REFERENCE_RE.search(path.read_text(encoding="utf-8"))
    return None if match is None else match.group(2)


def compare_lock_to_tag(resolved: str | None, tag_sha: str | None) -> list[str]:
    """Stale-lock detection: the lock must hold what the channel points at now."""
    if tag_sha is None:
        return [f"--verify-tag: could not resolve {CANONICAL_REPO}@{MAJOR_TAG}; an unverifiable lock does not pass"]
    if resolved is None:
        return ["--verify-tag: uv.lock carries no resolved commit to compare"]
    if resolved != tag_sha:
        return [
            (
                f"--verify-tag: uv.lock resolves to {resolved} but "
                f"{MAJOR_TAG} now points at {tag_sha} — the lock is stale; run `uv lock --upgrade-package constellation-node-sdk`"
            )
        ]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the Gate_SDK moving-major pin.")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument(
        "--verify-tag",
        action="store_true",
        help="resolve the channel at the canonical remote and compare to uv.lock",
    )
    args = parser.parse_args(argv)

    errors = check_tree(args.root)

    if args.verify_tag:
        try:
            tag_sha = resolve_remote_tag(CANONICAL_REMOTE, MAJOR_TAG)
        except ValueError as exc:
            # Fails closed like any other unresolvable channel, but says which
            # of the two reasons it was.
            errors.append(f"--verify-tag: {exc}")
        else:
            errors.extend(compare_lock_to_tag(resolved_commit(args.root), tag_sha))
            if not errors:
                print(f"NETWORK: {CANONICAL_REPO}@{MAJOR_TAG} == uv.lock {tag_sha}")

    if errors:
        print("FAIL")
        print("\n".join(errors))
        return 1
    mode = "offline + networked" if args.verify_tag else "offline"
    resolved = resolved_commit(args.root)
    if resolved is None:
        # check_tree() already accepts a tree with no uv.lock, so this is
        # reachable. Printing "PASS ... -> None" in a build log reads as a pin
        # that resolved to nothing; say what is actually true instead.
        print(f"PASS CEG pin {CANONICAL_REPO}@{MAJOR_TAG} ({mode}; no uv.lock, no resolved commit recorded)")
        return 0
    print(f"PASS CEG pin {CANONICAL_REPO}@{MAJOR_TAG} ({mode}) -> {resolved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
