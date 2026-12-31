"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, proof, answer-key]
owner: engine-team
status: active
--- /L9_META ---

Check the answer key against source. It reads git checkouts and writes nothing.

    python3 -I key_check.py --corpus DIR            # DIR/<repository> for each name in CORPUS.jsonl
    python3 -I key_check.py --diff CHANGE.patch     # does a builder's change carry something of the key?

``--corpus`` proves two things at the commits CORPUS.jsonl names. Every key item is on the line it
cites. And the key is complete: each question's rule, written out below as code, finds exactly the
items the key lists. Files are read from the commit, never from the working tree. Exit 0 only when
both hold for every question; a missing repository, commit or tag is a failure, not a skip.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECKOUT = re.compile(r"^\s*repository:\s*[\"']?Quantum-L9/([\w.-]+?)[\"']?\s*(?:#.*)?$")
SHA = r"([0-9a-f]{40})"


def records(name):
    rows = [json.loads(line) for line in (HERE / name).read_text("utf-8").splitlines() if line.strip()]
    return [row for row in rows if "_l9_meta" not in row]


class Corpus:
    """The public repositories, each at its pinned commit."""

    def __init__(self, root, pins):
        self.root, self.pins, self._lines = Path(root), pins, {}
        self.files = {name: self._git(name, "ls-tree", "-r", "--name-only", "-z", pin).split("\0") for name, pin in pins.items()}

    def _git(self, repository, *args):
        command = ["git", "-C", str(self.root / repository), *args]
        return subprocess.run(command, capture_output=True, check=True).stdout.decode("utf-8", "replace")

    def lines(self, repository, path):
        if (repository, path) not in self._lines:
            text = self._git(repository, "show", f"{self.pins[repository]}:{path}") if path in self.files[repository] else ""
            self._lines[repository, path] = text.splitlines()
        return self._lines[repository, path]

    def tag(self, repository, name):
        return self._git(repository, "rev-parse", f"refs/tags/{name}^{{commit}}").strip()

    def find(self, pattern, keep):
        """(repository, path, line number, first group) of each match in the files ``keep`` accepts."""
        for repository, paths in self.files.items():
            for path in paths:
                if path and keep(repository, path):
                    for number, text in enumerate(self.lines(repository, path), 1):
                        if match := re.search(pattern, text):
                            yield repository, path, number, match[1]


def in_ci(_repository, path):
    return path.startswith(".github/") and path.endswith((".yml", ".yaml"))


def checkouts(corpus):
    """Literal checkouts of another corpus repository."""
    for repository, path, number, target in corpus.find(CHECKOUT, in_ci):
        if target != repository and target in corpus.pins:
            yield repository, path, number, target


def j1(corpus):
    pattern = rf"^\s*uses:\s*Quantum-L9/l9-ci-debt-resolver/\.github/workflows/resolver-feedback\.yml@{SHA}"
    return corpus.find(pattern, lambda r, p: r != "l9-ci-debt-resolver" and in_ci(r, p))


def j2(corpus):
    found = [row for row in checkouts(corpus) if "l9-ci-core" not in (row[0], row[3])]
    pairs = {(row[0], row[3]) for row in found}
    return [(r, p, n, f"Quantum-L9/{t}") for r, p, n, t in found if (t, r) in pairs]


def j3(corpus):
    yield from ((r, p, n, f"Quantum-L9/{t}") for r, p, n, t in checkouts(corpus) if t == "l9-harness")
    yield from corpus.find(r"^\s*producer:\s*(Quantum-L9/l9-harness)\s*$", lambda _r, p: p == ".l9/bindings.yaml")


def j4(corpus):
    first = list(
        corpus.find(
            r"\"@quantum-l9/llm-router\":\s*\"([^\"]+)\"",
            lambda r, p: r != "LLM-Router" and p.rsplit("/", 1)[-1] == "package.json",
        )
    )
    ring = {row[0] for row in first}
    return first + [(r, p, n, f"Quantum-L9/{t}") for r, p, n, t in checkouts(corpus) if t in ring]


def j5(corpus):
    pattern = r"constellation-node-sdk(?: = \{.*(tag = \"[^\"]+\")|(==[\w.]+))"
    for repository, path, number, _ in corpus.find(rf"({pattern})", lambda r, p: r != "Gate_SDK" and p == "pyproject.toml"):
        match = re.search(pattern, corpus.lines(repository, path)[number - 1])
        yield repository, path, number, match[1] or match[2]


def j6(corpus):
    return corpus.find(rf"^\s*(?:- )?uses:\s*actions/dependency-review-action@{SHA}", in_ci)


def j7(corpus):
    for repository, path, number, _ in corpus.find(r"^name = \"(starlette)\"$", lambda _r, p: p == "uv.lock"):
        version = re.search(r"\"([\d.]+)\"", corpus.lines(repository, path)[number])[1]
        if tuple(map(int, version.split("."))) < (1, 10, 0):
            yield repository, path, number + 1, version


def j8(corpus):
    commit = corpus.tag("l9-assurance", "v2.2.0")
    return corpus.find(rf"({commit})", lambda r, p: r != "l9-assurance" and p.startswith(".github/"))


def s1(corpus):
    name = None
    path = ".github/workflows/resolver-feedback.yml"
    for number, text in enumerate(corpus.lines("l9-ci-debt-resolver", path), 1):
        if text.startswith("permissions:"):
            return
        if match := re.match(r"^ {6}([\w-]+):\s*$", text):
            name = (number, match[1])
        elif name and re.match(r"^ {8}required: true\s*$", text):
            yield "l9-ci-debt-resolver", path, *name


def s2(corpus):
    pattern = r"getenv\(\"([A-Z_]+)\", \"0\"\)"
    return corpus.find(pattern, lambda r, p: (r, p) == ("l9-pr-repair", "src/pr_repair/config.py"))


def s3(corpus):
    pattern = r"(?:getenv|_env_\w+)\(\"(GATE_[A-Z_]+)\""
    return corpus.find(pattern, lambda r, p: (r, p) == ("Gate_SDK", "src/constellation_node_sdk/gate/config.py"))


def s4(corpus):
    path = "l9_conformance/runner.py"
    lines = corpus.lines("l9-conformance", path)
    for number, text in enumerate(lines, 1):
        if "add_argument(" in text:
            for offset, part in enumerate(lines[number - 1 : number + 1]):
                if match := re.search(r"\"(--[a-z-]+)\"", part):
                    yield "l9-conformance", path, number + offset, match[1]
                    break


RULES = {"J1": j1, "J2": j2, "J3": j3, "J4": j4, "J5": j5, "J6": j6, "J7": j7, "J8": j8, "S1": s1, "S2": s2, "S3": s3, "S4": s4}


def check_corpus(root):
    pins = {name: commit for row in records("CORPUS.jsonl") for name, commit in row["pins"].items()}
    corpus, key, faults = Corpus(root, pins), records("KEY.jsonl"), []
    if {row["q"] for row in key} != set(RULES) or {row["q"] for row in records("QUESTIONS.jsonl")} != set(RULES):
        faults.append("the questions, the key and the rules do not name the same questions")
    for row in key:
        lines = corpus.lines(row["repository"], row["path"])
        if row["commit"] != pins[row["repository"]]:
            faults.append(f"{row['item']}: the commit is not the pinned one")
        if not 0 < row["line"] <= len(lines) or row["value"] not in lines[row["line"] - 1]:
            faults.append(f"{row['item']}: the value is not on {row['repository']}:{row['path']}:{row['line']}")
    for question, rule in RULES.items():
        listed = {(r["repository"], r["path"], r["value"]) for r in key if r["q"] == question}
        found = {(repository, path, value) for repository, path, _, value in rule(corpus)}
        faults += [f"{question}: in source, not in the key: {item}" for item in sorted(found - listed)]
        faults += [f"{question}: in the key, not found by the rule: {item}" for item in sorted(listed - found)]
        sys.stdout.write(f"{question}: {len(listed)} key items, {len(found)} found in source\n")
    return faults


def check_diff(path):
    """What an added line shares with the key. Each hit is judged and recorded; none is waved through."""
    added = [text[1:] for text in Path(path).read_text("utf-8").splitlines() if text.startswith("+") and not text.startswith("+++")]
    words = {row["path"] for row in records("KEY.jsonl")} | {row["value"] for row in records("KEY.jsonl")}
    words |= {row["text"] for row in records("QUESTIONS.jsonl")} | {"KEY.jsonl", "QUESTIONS.jsonl"}
    return [f"the change adds {word!r}" for word in sorted(words) if any(word in text for text in added)]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--corpus")
    choice.add_argument("--diff")
    args = parser.parse_args()
    faults = check_corpus(args.corpus) if args.corpus else check_diff(args.diff)
    sys.stdout.write("".join(f"FAIL {fault}\n" for fault in faults) or "OK\n")
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main())
