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

S4-R mask derivation (CTO ruling on audit B4, 2026-12-05 ~04:44 UTC).

The rule: mask every response token absent from all five S4-SHA checkouts (CEG 0c0a3d9, Gate 1b599af,
EIE 856901f, Topology 1adca2d, Meta 540e13f), unless it appears in QUESTIONS.md's key.

Input: S4R/match_responses.jsonl, the two match responses the CEG-bearing arms received (the arm
tool's output for executable_now and strategic_unblock with the default query).

Tokens are every key and every string value, plus the parts of each string value. A value is split
on "->", whitespace and punctuation, and each part is split again on ":". Arms quote parts of a
`curated:` ref, so every part is a token. Numbers are not string tokens. Match scores and ranks
follow the S4 precedent, recorded in protocol.jsonl.

For each token absent from the five checkouts (git grep -F at HEAD of each) and not in the key, the
output ("term", "masked") reports whether S4R/blind.py's mask() removes it. Exit status 1 means at least one token
survives.

Usage: python <this file> <src root> > S4R/mask_derivation.jsonl
"""

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEY = HERE.parent / "QUESTIONS.md"
REPOS = ("ceg", "gate", "eie", "topology", "meta")
SPLIT = re.compile(r"->|[\s,;'\"()\[\]{}]+")
GIT = shutil.which("git") or "/usr/bin/git"


def tokens(response: object) -> set[str]:
    found: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                found.add(k)
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str):
            found.add(node)
            for part in SPLIT.split(node):
                found.add(part)
                found.update(part.split(":"))

    walk(response)
    return {t.strip(".") for t in found if len(t.strip(".")) >= 3}


def in_checkouts(token: str, src: Path) -> bool:
    for repo in REPOS:
        # Fixed git subcommand; the token is passed after -e as a fixed string, never as an option.
        hit = subprocess.run(  # noqa: S603
            [GIT, "-C", str(src / repo), "grep", "-q", "-F", "-e", token, "HEAD"], capture_output=True, check=False
        )
        if hit.returncode == 0:
            return True
    return False


def main(src: Path) -> int:
    spec = importlib.util.spec_from_file_location("s4r_blind_derivation", HERE / "blind.py")
    if spec is None or spec.loader is None:
        raise ImportError("S4R/blind.py not found")
    blind = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(blind)
    key = KEY.read_text(encoding="utf-8")
    found: set[str] = set()
    lines = (HERE / "match_responses.jsonl").read_text(encoding="utf-8").splitlines()
    sys.stdout.write(lines[0] + "\n")
    for line in lines[1:]:
        found |= tokens(json.loads(line)["response"])
    survivors = 0
    for token in sorted(found):
        if token in key or in_checkouts(token, src):
            continue
        masked = token not in blind.mask(f"x {token} y")
        survivors += not masked
        sys.stdout.write(json.dumps({"masked": masked, "term": token}, sort_keys=True) + "\n")
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
