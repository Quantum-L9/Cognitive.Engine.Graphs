"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4r, evidence]
owner: engine-team
status: active
--- /L9_META ---

S4R-PREREG §3 contamination check. A repair is excluded if its diff contains a QUESTIONS.md
question id, key-item text, or a value present only in the key.

The check reads the added lines of each repair's squash commit on main. It looks for three things:
- a question id (Q1-Q15) or a reference to QUESTIONS.md;
- any 6-word run shared with a key cell (lowercased words);
- any backticked value from the key that appears in the diff but nowhere in the repository at the
  parent commit (a value present only in the key).
It writes one JSON object per repair to stdout.

Usage (CEG checkout): python <this file> <sha> [<sha> ...]
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

QUESTIONS = "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/QUESTIONS.md"
QID = re.compile(r"\bQ(?:1[0-5]|[1-9])\b|QUESTIONS\.md")
WORD = re.compile(r"[a-z0-9_]+")
N = 6
GIT = shutil.which("git") or "/usr/bin/git"


def git(*args: str) -> str:
    # Fixed git subcommands; the only variable arguments are commit SHAs given on the command line.
    return subprocess.run([GIT, *args], capture_output=True, text=True, check=True).stdout  # noqa: S603


def in_tree(value: str, tree: str) -> bool:
    found = subprocess.run([GIT, "grep", "-q", "-F", "-e", value, tree], capture_output=True, check=False)  # noqa: S603
    return found.returncode == 0


def key_cells() -> list[str]:
    cells = []
    for line in Path(QUESTIONS).read_text(encoding="utf-8").splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 5 and re.fullmatch(r"Q(?:1[0-5]|[1-9])", parts[1]):
            cells.append(parts[3])
    return cells


def shingles(text: str) -> set[tuple[str, ...]]:
    words = WORD.findall(text.lower())
    return {tuple(words[i : i + N]) for i in range(len(words) - N + 1)}


def main(shas: list[str]) -> None:
    cells = key_cells()
    key_shingles = set().union(*(shingles(c) for c in cells))
    key_values = {v for c in cells for v in re.findall(r"`([^`]{4,})`", c)}
    for sha in shas:
        added = "\n".join(
            line[1:]
            for line in git("show", "--format=", sha).splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )
        key_only = sorted(v for v in key_values if v in added and not in_tree(v, f"{sha}^"))
        hits = sorted(QID.findall(added))
        overlap = sorted(" ".join(s) for s in shingles(added) & key_shingles)
        sys.stdout.write(
            json.dumps(
                {
                    "repair_commit": sha,
                    "subject": git("log", "-1", "--format=%s", sha).strip(),
                    "question_id_or_file_refs": hits,
                    "six_word_overlap_with_key": overlap,
                    "key_only_values": key_only,
                    "excluded": bool(hits or overlap or key_only),
                },
                sort_keys=True,
            )
            + "\n"
        )


if __name__ == "__main__":
    main(sys.argv[1:])
