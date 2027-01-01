#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [ci-findings, lowering, sync, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Lower what the CI producers already published about public repositories into native ``sync`` batches.

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-CIF. Offline and deterministic: recorded GitHub REST answers in,
ordered ``{entity_type, batch}`` payloads and a manifest out. It reads no network and sends nothing.

    python tools/lower_ci_findings.py --reads READS.jsonl --out OUT_DIR [--allow TEXT ...]

``READS.jsonl`` holds one JSON object per read of one repository (a line carrying only ``_l9_meta`` is skipped)::

    {"schema": "ceg.ci-findings-read/v1", "repository": "<owner>/<name>", "read_at": "2026-12-31T09:30:00Z",
     "visibility": [{"repository": "<owner>/<name>", "status": 200, "body": {...}}],   GET /repos/{r}
     "alerts":     [...],                                   GET /repos/{r}/code-scanning/alerts
     "scans":      [{"job": {...}, "analyses": [...], "aggregate": {...}}],            what one sink leg left
     "items":      [...],                                   GET /repos/{r}/issues?state=all
     "receipts":   [...],                                   l9-core-analyze-receipt.json files
     "runs":       [...],                                   GET /repos/{r}/actions/runs/{id}
     "assurance":  [...]}                                   counted, never read

Rules, each one tested in ``tests/unit/test_lower_ci_findings.py``. Core means ``Quantum-L9/l9-ci-core``.

* Three kinds of fact stay three labels. ``ScannerFinding``: a code scanning alert in one of the sink's
  ``l9-central/`` categories. ``JobFailure``: a remediation item of kind ``run``. ``SuiteRun``: an Analyze receipt,
  which is evidence of one run at one revision and never a current state.
* An input is refused unless GitHub's own answer in the same read proves its repository public (Core AGENTS.md
  section 111, ``target_visibility.classify``). The refusal names nothing.
* A remediation item counts only with Core's marker AND an accepted creator: anyone can write a marker.
  The job and the workflow in its body are used only when they reproduce the key in the marker (``remediation_items.run_key``).
  A job name with an ``a/b`` pair that the read does not prove a public repository is withheld and counted.
* What one read of a run was asked for and does not prove public, no read of that run names, in any order. A read's
  own repository is proven by that read, and an answer that denies it refuses the run.
* A job name, and a rule id of a repository's own rulepack, can hold any word. It is written only if the caller's
  list ``allowed`` holds exactly that text; the list is empty by default. What is left out is counted, and the
  finding stays. The list opens no other rule: a name that is not proven public stays out although it is listed, and
  so does a text with a character this tool does not write (``_CHECK``, ``_RULE``).
* Before anything leaves ``lower``, every text in it is searched for a repository that the run does not prove
  public (``require_public_names``). It is the last look: each field has its own rule before it. In the fields of
  free text the bare name of such a repository counts too, as a whole word.
* Every node is immutable and every read adds its own evidence edges, so load order cannot matter: the newest
  ``CiObservation`` a finding is linked to by ``OPEN_AT``, ``CLOSED_AT`` or ``SET_ASIDE_AT`` is its last stated state.
* ``CLOSED_AT`` needs the producer's own rule. An alert: state ``fixed``, and the newest analysis of its category
  until the fix is shown complete at one revision. An item: closed as completed by an accepted creator.
  ``SET_ASIDE_AT``: the producer says that it does not count (dismissed, or closed as not planned), not that it is gone.
* Absence says nothing. What a read does not carry gets no row, and there are no withdrawal rows. Every read of
  the alerts or the items leaves its ``CiObservation``, with or without findings: a finding that the newest
  one of its repository and source does not state is ``unconfirmed``, never ended.
* ``RAN_IN`` names the workflow a failing job belongs to. It is ``observed`` when the item's key proves it, and
  ``inferred`` when the job is a called workflow's and its run names exactly one. A shared workflow is a shared
  surface: it does not say why anything failed.
* No assurance verdict is read. One is removed before anything else looks at the input, and counted.
* Titles, bodies, messages, paths of findings, logs and test names are never copied into a row.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from string import ascii_letters, digits
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.lower_topology_packets import (
    LEVEL_CONFIDENCE,
    MAX_BATCH,
    MAX_EVIDENCE_REF,
    MAX_SOURCE_REF,
    canonical,
    sha256,
)
from tools.path_policy import PathPolicyError, resolve_existing_file_under_root, resolve_root, resolve_under_root

READ_SCHEMA = "ceg.ci-findings-read/v1"
MANIFEST_SCHEMA = "ceg.ci-findings-lower/v1"
PRODUCER = "l9-ci-core"
LISTS = ("visibility", "alerts", "scans", "items", "receipts", "runs", "assurance")

# Restated from Core at 9c9f77a7624fdfd614c871ba917fc9096d6a95a2; each names its owner there.
CORE_REPOSITORY = "Quantum-L9/l9-ci-core"  # tools/remediation_items.py CORE_REPOSITORY
ITEM_SCHEMA = "l9-remediation-item/v1"  # tools/remediation_items.py SCHEMA, MARKER
MARKER = re.compile(r"<!-- l9-remediation-item/v1 kind=([a-z-]+) key=([0-9a-f]{64}) -->")
ITEM_JOB_END = "** did not succeed."
CORE_LEGS = {  # tools/remediation_items.py CORE_LEGS, LEG: a leg keeps Core's key wherever it runs
    "Full suite ": ".github/workflows/nightly-full-suite.yml",
    "Nightly ": ".github/workflows/nightly-sink.yml",
}
LEG = re.compile(r"(?:^|\s)([A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+)$")
SINK_LEG = "Nightly "
CATEGORY_PREFIX = "l9-central/"  # tools/nightly_sink.py CATEGORY_PREFIX
CODEQL_PREFIX = "codeql-"
SINGLE_TOOL_CATEGORIES = frozenset({"biome", "bandit", "gitleaks", "no-bytecode", "sha-pins", "actionlint"})
UPLOAD_STEP = "Upload SARIF to code scanning"  # .github/workflows/nightly-sink.yml, runs only if no scanner failed
AGGREGATE_SCHEMA = "l9.core-instance-aggregate/v1"  # .github/actions/aggregate-required-instances/aggregate.py
RECEIPT_SCHEMA = "l9.core-analyze-receipt/v4"  # tools/analyze_receipt.py SCHEMA
OUTCOMES = frozenset({"pass", "fail", "incomplete", "cancelled", "unknown"})  # analyze_receipt.py final_result
SOURCES = {"alerts": "code-scanning", "items": "remediation-items"}  # list -> what it is a read of
ITEM_CREATOR = "l9-nightly-dispatch[bot]"  # the identity Core's nightlies publish with
ASSURANCE_SCHEMAS = ("l9.assurance", "l9.core-nightly-shadow/")

NODE_TYPES = {  # entity_type -> (label, id property), sync order
    "ci-repositories": ("Repository", "repository_id"),
    "ci-observations": ("CiObservation", "observation_id"),
    "ci-workflows": ("CiWorkflow", "workflow_id"),
    "ci-records": ("CiRecord", "record_ref"),
    "scanner-findings": ("ScannerFinding", "finding_id"),
    "job-failures": ("JobFailure", "finding_id"),
    "suite-runs": ("SuiteRun", "suite_run_id"),
}
_STATES = {"open-at": "OPEN_AT", "closed-at": "CLOSED_AT", "set-aside-at": "SET_ASIDE_AT"}
_FINDINGS = {"scanner-finding": "ScannerFinding", "job-failure": "JobFailure"}
EDGE_TYPES = {  # entity_type -> (from label, relationship type, to label)
    **{f"{k}-{s}": (label, t, "CiObservation") for k, label in _FINDINGS.items() for s, t in _STATES.items()},
    **{f"{k}-found-in": (label, "FOUND_IN", "Repository") for k, label in _FINDINGS.items()},
    **{f"{k}-recorded-as": (label, "RECORDED_AS", "CiRecord") for k, label in _FINDINGS.items()},
    "job-failure-ran-in": ("JobFailure", "RAN_IN", "CiWorkflow"),
    "suite-run-ran-for": ("SuiteRun", "RAN_FOR", "Repository"),
}
NO_RETIREMENT = "Absence is not an end: what a read does not carry gets no row, and this run emits no withdrawal rows."

_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_CHECK = re.compile(r"[\w .,:/()\[\]+@#=-]{1,200}")
_RULE = re.compile(r"[\w./:@+-]{1,200}")
_NOT_WRITTEN = "with a character or length that is not written"
_INSTANCE = re.compile(r"[A-Za-z0-9._-]{1,64}")
_LEG_ID = re.compile(r"[A-Za-z0-9._-]{1,200}")
_WORKFLOW_PATH = re.compile(r"\.github/workflows/[\w.-]{1,180}")  # GitHub reads no folder below it
_CALLED = re.compile(r"([^/\s]+/[^/\s]+)/(\.github/workflows/[^@\s]+)@\S+")
_BODY_WORKFLOW = re.compile(r"^- Workflow: `([^`\n]+)` `([^`\n]+)`$", re.MULTILINE)
_BODY_RUN = re.compile(r"^- Run: https://github\.com/([^/\s]+/[^/\s]+)/actions/runs/(\d{1,20})\b", re.MULTILINE)

# The only word pairs a/b that are written and name no repository. Everything else of that form needs proof.
_FORMS = re.compile(  # whole texts that this reader builds; a group is the repository in one
    rf"""{re.escape(MANIFEST_SCHEMA)}
    | {_WORKFLOW_PATH.pattern}
    | ci-read:sha256:[0-9a-f]{{64}}/(?:code-scanning|remediation-items|[0-9a-f]{{64}}@[0-9TZ:-]{{20}})
    | workflow:({_REPOSITORY.pattern})/{_WORKFLOW_PATH.pattern}
    | (?:ci-finding:)?github:({_REPOSITORY.pattern})/(?:issues|code-scanning/alerts|code-scanning/analyses|actions/runs)
      /[0-9]+(?:/attempts/[0-9]+)?""",
    re.VERBOSE,
)
RULE_WORDS = re.compile(  # rule ids of Core's own scanners are paths of fixed, public words: js/xss, lint/style/useConst
    "actions|cpp|cs|go|java|js|py|rb|rust|swift|android|angular|diagnostics|summary|web|critical|high|medium"  # CodeQL
    "|assist|lint|a11y|complexity|correctness|nursery|performance|security|source|style|suspicious"  # Biome
)
FREE_TEXTS = frozenset({"check", "rule_id", "instance", "path"})  # every other text is built by this reader


class LoweringError(ValueError):
    """The supplied reads cannot be lowered as given. The message never names a repository."""


def _time(value: Any, what: str) -> str:
    """UTC to the second in one fixed width, so that text order is time order."""
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise LoweringError(f"{what} is not an ISO-8601 time") from exc
    if moment.tzinfo is None:
        raise LoweringError(f"{what} needs a UTC offset")
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _optional_time(value: Any) -> str:
    try:
        return _time(value, "time")
    except LoweringError:
        return ""


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _revision(value: Any) -> str:
    return f"git:{value}" if isinstance(value, str) and _SHA.fullmatch(value) else ""


def _ordered(value: Any) -> Any:
    """``value`` with every list in one order. No rule here reads the order of a list."""
    if isinstance(value, Mapping):
        return {key: _ordered(entry) for key, entry in value.items()}
    if isinstance(value, list):
        return sorted(map(_ordered, value), key=canonical)
    return value


def _is_assurance(value: Any) -> bool:
    return isinstance(value, Mapping) and str(value.get("schema", "")).startswith(ASSURANCE_SCHEMAS)


def without_assurance(value: Any) -> tuple[Any, int]:
    """``value`` with every assurance verdict removed, wherever it is, and how many there were."""
    if isinstance(value, Mapping):
        named = [entry for key, entry in value.items() if "assurance" in str(key).lower()]
        removed = sum(len(entry) if isinstance(entry, list) else 1 for entry in named)
        rest = {key: entry for key, entry in value.items() if "assurance" not in str(key).lower()}
        clean = {key: without_assurance(entry) for key, entry in rest.items() if not _is_assurance(entry)}
        removed += sum(map(_is_assurance, rest.values()))
        return {key: entry for key, (entry, _) in clean.items()}, removed + sum(n for _, n in clean.values())
    if isinstance(value, list):
        kept = [without_assurance(entry) for entry in value if not _is_assurance(entry)]
        return [entry for entry, _ in kept], len(value) - len(kept) + sum(n for _, n in kept)
    return value, 0


def public_repositories(answers: Iterable[Any]) -> dict[str, Mapping[str, Any]]:
    """Lower-case name -> GitHub's answer, only for the repositories these answers prove public.

    Core's ``target_visibility.classify``: 200 for that very name, ``private: false`` and no other ``visibility``.
    One answer that says otherwise wins over one that proves it.
    """
    proven: dict[str, Mapping[str, Any]] = {}
    refused: set[str] = set()
    for answer in answers:
        body, name = _map(_map(answer).get("body")), str(_map(answer).get("repository", "")).lower()
        if (
            _map(answer).get("status") == 200
            and _REPOSITORY.fullmatch(name)
            and str(body.get("full_name", "")).lower() == name
            and body.get("private") is False
            and body.get("visibility", "public") == "public"
        ):
            proven[name] = body
        else:
            refused.add(name)
    return {name: body for name, body in proven.items() if name not in refused}


def word_pairs(text: str) -> list[str]:
    """Every ``a/b`` in a text that could be ``owner/name``, in lower case, also inside an address or a longer path."""
    word = f"{ascii_letters}{digits}-"
    ends = [(a[len(a.rstrip(word)) :], b[: len(b) - len(b.lstrip(f"{word}._"))]) for a, b in pairwise(text.split("/"))]
    return [f"{owner.lstrip('-')}/{name}".lower() for owner, name in ends if owner.lstrip("-") and name]


def bare_names(repositories: Iterable[str]) -> frozenset[str]:
    """The names of these repositories without their owners, in lower case."""
    names = {name.partition("/")[2].lower().removesuffix(".git").rstrip(".") for name in repositories}
    return frozenset(name for name in names if name.strip("._-"))


def has_bare_name(text: str, bare: Iterable[str]) -> bool:
    """Whether a text holds one of these names as a whole word. Only a letter or a digit beside it makes it none."""
    text = text.removeprefix(".github/workflows/").removesuffix(".yml").removesuffix(".yaml").lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", text) for name in bare)


def _rule_word(pair: str) -> bool:
    return any(map(RULE_WORDS.fullmatch, pair.split("/")))


def no_rule_words(bare: frozenset[str]) -> frozenset[str]:
    return frozenset(name for name in bare if not RULE_WORDS.fullmatch(name))


def _names_hidden(text: str, field: str, public: frozenset[str], bare: frozenset[str]) -> bool:
    form = _FORMS.fullmatch(text)
    pairs = word_pairs(text if form is None else form[1] or form[2] or "")
    if field == "rule_id":
        pairs, bare = [pair for pair in pairs if not _rule_word(pair)], no_rule_words(bare)
    return not public.issuperset(pairs) or (field in FREE_TEXTS and has_bare_name(text, bare))


def require_public_names(value: Any, public: frozenset[str], bare: frozenset[str], field: str = "") -> None:
    """Refuse to write a text that names a repository outside ``public``, whatever field it is in."""
    if isinstance(value, Mapping):
        for key, entry in value.items():
            require_public_names(str(key), public, bare)
            require_public_names(entry, public, bare, str(key))
    elif isinstance(value, list):
        for entry in value:
            require_public_names(entry, public, bare, field)
    elif isinstance(value, str) and _names_hidden(value, field, public, bare):
        raise LoweringError("a text to be written names a repository that is not proven public")


def item_key(*parts: str) -> str:
    """Core's identity of an item: SHA-256 over its schema, kind and fixed fields."""
    return sha256("\n".join((ITEM_SCHEMA, *parts)).encode()).removeprefix("sha256:")


def proven_job(key: str, body: str) -> tuple[str, list[tuple[str, str]]] | None:
    """The job a run item is about and its workflows ``(repository, path)``, if they reproduce ``key``."""
    first = body.split("\n", 1)[0]
    stated = _BODY_WORKFLOW.search(body)
    if not first.startswith("**") or not first.endswith(ITEM_JOB_END) or stated is None:
        return None
    name = first.removesuffix(ITEM_JOB_END).partition("** / **")[2]
    source, path = stated.groups()
    leaf = name.rsplit(" / ", 1)[-1]
    for start, workflow in CORE_LEGS.items():
        if leaf.startswith(start) and LEG.search(leaf):
            if item_key("run", CORE_REPOSITORY.lower(), workflow, leaf) != key:
                return None
            return leaf, [(CORE_REPOSITORY, workflow)]
    return (name, [(source, path)]) if item_key("run", source.lower(), path, name) == key else None


class _Read:
    """One repository at one time, proven public, with its lists in canonical order."""

    def __init__(self, document: Any) -> None:
        if not isinstance(document, Mapping) or document.get("schema") != READ_SCHEMA:
            raise LoweringError(f"an input is not a {READ_SCHEMA} document")
        clean, self.assurance = without_assurance(dict(document))
        if set(clean) - {"schema", "repository", "read_at", *LISTS}:
            raise LoweringError("an input has a key that this reader does not know")
        lists: dict[str, list[Any]] = {}
        for name in LISTS:
            entries = clean.get(name, [])
            if not isinstance(entries, list):
                raise LoweringError(f"{name} of an input is not a list")
            unique = {canonical(entry): entry for entry in map(_ordered, entries)}
            lists[name] = [unique[key] for key in sorted(unique)]
        self.lists = lists
        self.sources = [source for name, source in SOURCES.items() if name in clean]
        self.public = public_repositories(lists["visibility"])
        self.denied = {str(_map(a).get("repository", "")).lower() for a in lists["visibility"]} - set(self.public)
        self.unproven: set[str] = set()  # names that this read was asked for and could not prove
        self.withheld: frozenset[str] = frozenset()  # names that another read of the run could not prove
        self.bare: frozenset[str] = frozenset()  # of every hidden repository that the run knows
        home = self.public.get(str(clean.get("repository", "")).lower())
        if home is None:
            raise LoweringError("an input's repository is not proven public by GitHub's answer in the same read")
        self.repository = str(home["full_name"])
        self.default_ref = f"refs/heads/{home.get('default_branch')}"
        self.at = _time(clean.get("read_at"), "read_at of an input")
        head = {"schema": READ_SCHEMA, "repository": self.repository, "read_at": self.at, "sources": self.sources}
        self.digest = sha256(canonical({**head, **{name: held for name, held in lists.items() if held}}))
        self.reference = f"ci-read:{self.digest}"

    @property
    def slug(self) -> str:
        return self.repository.lower()

    def name_of(self, repository: str) -> str:
        """The repository's full name as GitHub writes it, or ``""`` unless it is proven public."""
        name = repository.lower()
        if name not in self.public or name in self.withheld:
            self.unproven.add(name)
            return ""
        return str(self.public[name]["full_name"])

    def names_unproven(self, text: str, central_rule: bool = False) -> bool:
        """Whether a text names a repository that this read does not prove public, whoever owns it.

        Any ``owner/name`` counts: nothing tells a repository from another word pair, and a wrong guess would publish
        the name. The remedy is an answer about that repository, or a name of another form.
        """
        pairs = [pair for pair in word_pairs(text) if not (central_rule and _rule_word(pair))]
        return "" in set(map(self.name_of, pairs))  # asks for each one

    def mentioned(self, creators: frozenset[str]) -> set[str]:
        """Every repository named in a field of its own. Of the issues only accepted ones: anyone can write one."""
        runs = list(map(_map, self.lists["runs"]))
        called = [_map(entry).get("path") for run in runs for entry in run.get("referenced_workflows") or []]
        names = [_map(run.get("repository")).get("full_name") for run in runs]
        names += [str(path).partition("/.github/")[0] for path in called]
        names += [_map(receipt).get("repository") for receipt in self.lists["receipts"]]
        for scan in map(_map, self.lists["scans"]):
            names += [
                _map(scan.get("aggregate")).get("repository"),
                *LEG.findall(str(_map(scan.get("job")).get("name"))),
            ]
        for issue in map(_map, self.lists["items"]):
            body = str(issue.get("body"))
            if str(_map(issue.get("user")).get("login")) in creators and MARKER.search(body):
                names += [found[1] for form in (_BODY_WORKFLOW, _BODY_RUN) for found in form.finditer(body)]
        return {str(name).lower() for name in names if _REPOSITORY.fullmatch(str(name))}

    def run(self, repository: str, run_id: str) -> Mapping[str, Any]:
        """The one recorded run with this id in this repository, or nothing."""
        found = [
            run
            for run in map(_map, self.lists["runs"])
            if str(run.get("id")) == run_id
            and str(_map(run.get("repository")).get("full_name", "")).lower() == repository.lower()
        ]
        return found[0] if len(found) == 1 else {}


def _central_tool(instance: str) -> bool:
    """Whether the instance is one of Core's own scanners with fixed, public rules, and no Semgrep instance."""
    return instance in SINGLE_TOOL_CATEGORIES or instance.startswith(CODEQL_PREFIX)


def _concluded(instance: str, scan: Mapping[str, Any], revision: str) -> bool:
    """Whether the producer's records say that this instance concluded at this revision."""
    if _central_tool(instance):
        return True  # the upload step runs only when none of these scanners failed
    kind, name = ("consumer", instance[9:]) if instance.startswith("consumer-") else ("language", instance)
    aggregate = _map(scan.get("aggregate"))
    rows = [r for r in aggregate.get("instances") or [] if _map(r).get("id") == f"semgrep:{kind}:{name}"]
    return (
        aggregate.get("schema") == AGGREGATE_SCHEMA
        and aggregate.get("revision") == revision
        and len(rows) == 1
        and rows[0].get("completed") is True
    )


def _leg_window(read: _Read, scan: Mapping[str, Any]) -> tuple[str, str] | None:
    """When the sink's leg for this repository ran, if it finished before the read and its upload succeeded."""
    job, aggregate = _map(scan.get("job")), _map(scan.get("aggregate"))
    leg = str(job.get("name", "")).rsplit(" / ", 1)[-1]
    started, ended = _optional_time(job.get("started_at")), _optional_time(job.get("completed_at"))
    uploads = [s.get("conclusion") for s in map(_map, job.get("steps") or []) if s.get("name") == UPLOAD_STEP]
    if leg.lower() != (SINK_LEG + read.repository).lower() or uploads != ["success"]:
        return None
    if aggregate and str(aggregate.get("repository", "")).lower() != read.slug:
        return None
    return (started, ended) if started and ended and ended <= read.at else None


@dataclass(frozen=True)
class _Analysis:
    """One upload of one category to the default branch. ``leg_ended`` is empty unless it is shown complete."""

    sent: str
    leg_ended: str
    revision: str
    record: str


def _analysis(read: _Read, scan: Mapping[str, Any], analysis: Mapping[str, Any], instance: str) -> _Analysis:
    """Complete only if this very leg sent it, it reports no error, and the instance concluded at its revision."""
    window = _leg_window(read, scan)
    revision, sent = str(analysis.get("commit_sha", "")), _optional_time(analysis.get("created_at"))
    shown = (
        window is not None
        and window[0] <= sent <= window[1]
        and analysis.get("error") == ""
        and bool(_revision(revision))
        and type(analysis.get("id")) is int
        and _concluded(instance, scan, revision)
    )
    record = f"github:{read.slug}/code-scanning/analyses/{analysis.get('id')}"
    return _Analysis(sent, window[1] if shown and window else "", revision, record)


def scan_history(read: _Read) -> dict[str, list[_Analysis]]:
    """Sink instance -> every analysis of it that the read holds, the failed and the unproven ones too."""
    held: dict[str, dict[str, _Analysis]] = {}
    for scan in map(_map, read.lists["scans"]):
        for analysis in map(_map, scan.get("analyses") or []):
            instance = _instance(analysis.get("category"))
            if not instance or analysis.get("ref") != read.default_ref:
                continue
            entry = _analysis(read, scan, analysis, instance)
            known = held.setdefault(instance, {})
            if entry.leg_ended or entry.record not in known:  # one analysis may stand beside several legs
                known[entry.record] = entry
    return {instance: list(known.values()) for instance, known in held.items()}


def closing_analysis(history: Iterable[_Analysis], fixed: str) -> _Analysis | None:
    """The analysis that closed an alert at ``fixed``: the newest one until then, if it is shown complete.

    A failed or unproven one in between may be what turned the alert to fixed, so then nothing is shown. An analysis
    without a time could stand anywhere, so it leaves nothing shown either.
    """
    until = [entry for entry in history if entry.sent <= fixed]
    if not fixed or not until or not all(entry.sent for entry in until):
        return None
    newest = [entry for entry in until if entry.sent == max(e.sent for e in until)]
    proof = max(newest, key=lambda entry: entry.record)
    return proof if all(fixed <= entry.leg_ended for entry in newest) else None


def _instance(category: Any) -> str:
    """The sink's instance name of a category, with or without the trailing slash, or ``""``."""
    if not isinstance(category, str) or not category.startswith(CATEGORY_PREFIX):
        return ""
    name = category.removeprefix(CATEGORY_PREFIX).removesuffix("/")
    return name if _INSTANCE.fullmatch(name) else ""


class _Lowering:
    """Accumulates rows over every read, and the account of what was left out."""

    def __init__(self, creators: Mapping[str, frozenset[str]], allowed: frozenset[str]) -> None:
        self.creators = creators
        self.allowed = allowed
        self.nodes: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in NODE_TYPES}
        self.edges: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in EDGE_TYPES}
        self.left_out: Counter[str] = Counter()
        self.refused: Counter[str] = Counter()
        self.stated: dict[str, dict[str, str]] = {}  # finding -> time -> state
        self.newest: dict[tuple[str, str], str] = {}  # repository and source -> time of the newest read
        self.place: dict[str, tuple[str, str]] = {}  # finding -> repository and source
        self.kept_back: set[tuple[str, str]] = set()  # what was withheld, and of which finding

    def read(self, read: _Read) -> None:
        if read.assurance:
            self.left_out["assurance verdict"] += read.assurance
        for source in read.sources:
            self.observation(read, source)
            self.newest[read.slug, source] = max(self.newest.get((read.slug, source), ""), read.at)
        scans = scan_history(read)
        for alert in map(_map, read.lists["alerts"]):
            self.alert(read, alert, scans)
        newest: dict[str, Mapping[str, Any]] = {}
        for issue in map(_map, read.lists["items"]):
            key = self.accepted_item(read, issue)
            if not key:
                continue
            held = newest.get(key)
            if held is not None:
                self.left_out["older issue of one item"] += 1
            if held is None or int(issue["number"]) > int(held["number"]):  # Core: the newest wins
                newest[key] = issue
        for key, issue in sorted(newest.items()):
            self.item(read, key, issue)
        for receipt in map(_map, read.lists["receipts"]):
            self.receipt(read, receipt)

    def withhold(self, what: str, finding_id: str, why: str = "withheld") -> str:
        """The empty text to write instead; counted once per finding, however many reads hold it."""
        if (what, finding_id) not in self.kept_back:
            self.left_out[f"{what} {why}"] += 1
        self.kept_back.add((what, finding_id))
        return ""

    def listed(self, what: str, text: str, finding_id: str) -> str:
        """The text if the caller's list holds exactly it, else the empty text."""
        if not text or text in self.allowed:
            return text
        return self.withhold(what, finding_id, "not on the caller's list")

    # --- rows ---------------------------------------------------------------------

    def node(self, entity_type: str, row: dict[str, Any]) -> str:
        key = str(row[NODE_TYPES[entity_type][1]])
        held = self.nodes[entity_type].setdefault(key, row)
        if held != row:
            merged = {**held, **row}
            if any(merged[name] != value for name, value in held.items()):
                raise LoweringError(f"two inputs state different content for one {NODE_TYPES[entity_type][0]}")
            self.nodes[entity_type][key] = merged
        return key

    def edge(self, entity_type: str, ends: tuple[str, str], evidence_ref: str, source_ref: str, **extra: Any) -> None:
        if len(evidence_ref) > MAX_EVIDENCE_REF or len(source_ref) > MAX_SOURCE_REF:
            raise LoweringError("a reference is longer than the relationship row contract allows")
        row = {
            "from_id": ends[0],
            "to_id": ends[1],
            "evidence_ref": evidence_ref,
            "source_ref": source_ref,
            "confidence": LEVEL_CONFIDENCE["high"],
            "assertion_status": "observed",
            "polarity": "positive",
            **{name: value for name, value in extra.items() if value},
        }
        if self.edges[entity_type].setdefault(evidence_ref, row) != row:
            raise LoweringError("two inputs state different content for one evidence reference")

    def lasting_edge(self, entity_type: str, ends: tuple[str, str], source_ref: str, **extra: Any) -> None:
        """An edge that is the same in every read: its reference is a digest of what it states."""
        self.edge(entity_type, ends, f"ci-fact:{sha256(canonical([entity_type, *ends]))}", source_ref, **extra)

    def repository(self, read: _Read) -> str:
        return self.node("ci-repositories", {"repository_id": f"repo:{read.repository}"})

    def finding(self, read: _Read, kind: str, row: dict[str, Any], record: str, opened_at: Any) -> str:
        """A finding, the place it was found in and the producer's record of it."""
        row |= {"producer": PRODUCER, "repository_id": f"repo:{read.repository}"}
        finding_id = self.node(f"{kind}s", {name: value for name, value in row.items() if value})
        opened = _optional_time(opened_at)
        self.node("ci-records", {"record_ref": record} | ({"opened_at": opened} if opened else {}))
        self.lasting_edge(f"{kind}-found-in", (finding_id, self.repository(read)), finding_id)
        self.lasting_edge(f"{kind}-recorded-as", (finding_id, record), record)
        return finding_id

    def observation(self, read: _Read, source: str) -> str:
        row = {"observed_at": read.at, "repository_id": f"repo:{read.repository}", "source": source}
        return self.node("ci-observations", {"observation_id": f"{read.reference}/{source}"} | row)

    def state(self, read: _Read, kind: str, finding_id: str, state: str, source_ref: str, **extra: Any) -> None:
        """What one read states about one finding: an edge to that read's observation."""
        source = extra.pop("source")
        if self.stated.setdefault(finding_id, {}).setdefault(read.at, state) != state:
            raise LoweringError("two inputs state different states of one finding at one time")
        self.place[finding_id] = (read.slug, source)
        ends = (finding_id, self.observation(read, source))
        self.edge(f"{kind}-{state}", ends, self.evidence(read, finding_id), source_ref, **extra)

    def evidence(self, read: _Read, finding_id: str, about: str = "") -> str:
        """``ci-read:<digest>/<statement>@<time>``. The time ends it, so an edge can be matched to its read."""
        statement = sha256(canonical([finding_id, about])).removeprefix("sha256:")
        return f"{read.reference}/{statement}@{read.at}"

    # --- the three kinds ----------------------------------------------------------

    def rule_id(self, read: _Read, rule: str, central: bool, withheld: bool, record: str) -> str:
        if withheld or has_bare_name(rule, no_rule_words(read.bare) if central else read.bare):
            return self.withhold("rule id", record)
        return rule if central else self.listed("rule id", rule, record)

    def alert(self, read: _Read, alert: Mapping[str, Any], scans: Mapping[str, list[_Analysis]]) -> None:
        latest = _map(alert.get("most_recent_instance"))
        number, instance = alert.get("number"), _instance(latest.get("category"))
        address = f"https://github.com/{read.slug}/security/code-scanning/{number}"
        if type(number) is not int or str(alert.get("html_url", "")).lower() != address:
            self.left_out["alert of no known place"] += 1
            return
        if not instance:
            self.left_out["alert outside the sink's categories"] += 1
            return
        if latest.get("ref") != read.default_ref:
            self.left_out["alert outside the default branch"] += 1
            return
        given = _map(alert.get("rule")).get("id")
        rule = given if isinstance(given, str) and _RULE.fullmatch(given) else ""
        central = _central_tool(instance)
        withheld = read.names_unproven(rule, central)
        if withheld and not central:  # a repository's own rulepack may name anything
            raise LoweringError("an input names a repository that is not proven public")
        record = f"github:{read.slug}/code-scanning/alerts/{number}"
        state, revision, source_ref = str(alert.get("state")), str(latest.get("commit_sha", "")), record
        stated = {"open": "open-at", "dismissed": "set-aside-at"}.get(state)
        if state == "fixed":
            proof = closing_analysis(scans.get(instance, []), _optional_time(alert.get("fixed_at")))
            if proof is None:
                self.left_out["fixed alert without a complete scan"] += 1
                return
            stated, revision, source_ref = "closed-at", proof.revision, proof.record
        if stated is None:
            self.left_out["alert in an unknown state"] += 1
            return
        if given and not rule:
            self.withhold("rule id", record, _NOT_WRITTEN)
        rule = self.rule_id(read, rule, central, withheld, record)
        if has_bare_name(instance, read.bare):
            instance = self.withhold("scanner instance", record)
        row = {"finding_id": f"ci-finding:{record}", "kind": "scanner_finding", "instance": instance, "rule_id": rule}
        finding_id = self.finding(read, "scanner-finding", row, record, alert.get("created_at"))
        source = SOURCES["alerts"]
        self.state(
            read, "scanner-finding", finding_id, stated, source_ref, source=source, source_revision=_revision(revision)
        )

    def accepted_item(self, read: _Read, issue: Mapping[str, Any]) -> str:
        """The item's key when the issue is a run item that an accepted creator wrote here, else ``""``."""
        marker = MARKER.search(str(issue.get("body") or ""))
        if marker is None or "pull_request" in issue:
            self.left_out["issue without a marker"] += 1
            return ""
        if str(_map(issue.get("user")).get("login")) not in self.accepted(read):
            self.refused["remediation item of another creator"] += 1
            return ""
        address = f"https://github.com/{read.slug}/issues/{issue.get('number')}"
        if type(issue.get("number")) is not int or str(issue.get("html_url", "")).lower() != address:
            self.left_out["item of no known place"] += 1
            return ""
        if marker.group(1) != "run":
            kind = "security" if marker.group(1) == "security" else "another name"  # no text of an input
            self.left_out[f"item of kind {kind}"] += 1  # security items regroup alerts: they are the fact
            return ""
        return marker.group(2)

    def accepted(self, read: _Read) -> frozenset[str]:
        return self.creators.get(read.slug, frozenset()) | {ITEM_CREATOR}

    def item(self, read: _Read, key: str, issue: Mapping[str, Any]) -> None:
        state, reason = issue.get("state"), issue.get("state_reason")
        by_producer = str(_map(issue.get("closed_by")).get("login")) in self.accepted(read)
        stated = "open-at" if state == "open" else ""
        if state == "closed" and by_producer:
            stated = {"completed": "closed-at", "not_planned": "set-aside-at"}.get(str(reason), "")
        body = str(issue.get("body"))
        job = proven_job(key, body)
        given = job[0] if job else ""
        check = given if _CHECK.fullmatch(given) else ""
        record = f"github:{read.slug}/issues/{issue['number']}"
        finding_id = f"ci-finding:{read.slug}:{key}"
        withheld = read.names_unproven(check) or has_bare_name(check, read.bare)
        if job:  # a closed item only asks, like the line above: what it cannot prove holds for the whole run
            for repository, path in job[1]:
                self.workflow(read, finding_id, repository, path, record, keep=stated == "open-at")
            self.called_workflow(read, finding_id, job, body, keep=stated == "open-at")
        if not stated:
            self.left_out["item closed outside its producer's rule"] += 1
            return
        if withheld:  # it stays in GitHub's list for good, so it must not stop the run
            check = self.withhold("job name", finding_id)
        if given and not check:
            self.withhold("job name", finding_id, _NOT_WRITTEN)
        check = self.listed("job name", check, finding_id)
        if not job:
            self.left_out["job name that does not reproduce its item's key"] += 1
        row = {"finding_id": finding_id, "kind": "failing_job", "item_key": key, "check": check}
        self.finding(read, "job-failure", row, record, issue.get("created_at"))
        self.state(read, "job-failure", finding_id, stated, record, source=SOURCES["items"])

    def workflow(
        self, read: _Read, finding_id: str, repository: str, path: str, ref: str, *, keep: bool, **extra: Any
    ) -> None:
        name, path = read.name_of(repository), path.partition("@")[0]
        if not keep:
            return
        if not name:
            self.left_out["workflow of a repository not proven public"] += 1
            return
        if not _WORKFLOW_PATH.fullmatch(path):
            self.left_out["workflow with an unusable path"] += 1
            return
        if has_bare_name(path, read.bare):
            self.left_out["workflow whose file has the name of a repository not proven public"] += 1
            return
        row = {"workflow_id": f"workflow:{name}/{path}", "kind": "workflow", "repository_id": f"repo:{name}"}
        ends = (finding_id, self.node("ci-workflows", row | {"path": path}))
        self.edge("job-failure-ran-in", ends, self.evidence(read, finding_id, ends[1]), ref, **extra)

    def called_workflow(
        self, read: _Read, finding_id: str, job: tuple[str, list[tuple[str, str]]], body: str, *, keep: bool
    ) -> None:
        """The reusable workflow the job belongs to, when its run names exactly one.

        GitHub puts the calling job's name before a called workflow's job. A run that names several leaves open which
        one the job is in, and nothing here guesses it.
        """
        stated = _BODY_RUN.search(body)
        if " / " not in job[0] or stated is None:
            return
        if not read.name_of(stated[1]):  # the run's address is the evidence, and it names the repository
            self.left_out["called workflow of a run in a repository not proven public"] += keep
            return
        run = read.run(*stated.groups())
        called = list(map(_map, run.get("referenced_workflows") or []))
        found = _CALLED.fullmatch(str(called[0].get("path"))) if len(called) == 1 else None
        if found is None or found.groups() in job[1]:
            self.left_out["called workflow not named by the run alone"] += keep
            return
        self.workflow(
            read,
            finding_id,
            found[1],
            found[2],
            f"github:{stated[1].lower()}/actions/runs/{stated[2]}",
            keep=keep,
            assertion_status="inferred",
            confidence=LEVEL_CONFIDENCE["medium"],
            source_revision=_revision(called[0].get("sha")),
        )

    def receipt(self, read: _Read, receipt: Mapping[str, Any]) -> None:
        """One Analyze receipt: what ran at one exact revision, and how the receipt says it ended."""
        if receipt.get("schema") != RECEIPT_SCHEMA:
            self.left_out["receipt of another schema"] += 1
            return
        if str(receipt.get("repository", "")).lower() != read.slug:
            self.left_out["receipt of another repository"] += 1
            return
        run_id, attempt = str(receipt.get("run_id")), receipt.get("run_attempt")
        runs = [r for r in map(_map, read.lists["runs"]) if str(r.get("id")) == run_id]
        run = runs[0] if len(runs) == 1 else {}
        home = read.name_of(str(_map(run.get("repository")).get("full_name", "")))
        started = _optional_time(run.get("run_started_at"))
        if not home or not started or type(attempt) is not int or run.get("run_attempt") != attempt:
            self.left_out["receipt without its run"] += 1  # a receipt carries no time of its own
            return
        revision, outcome = _revision(receipt.get("tested_revision")), _map(receipt.get("verdict")).get("result")
        leg, path = str(receipt.get("matrix_id") or receipt.get("job")), str(receipt.get("workflow_path"))
        if not revision or outcome not in OUTCOMES or not _LEG_ID.fullmatch(leg):
            self.left_out["receipt without a revision, result or leg"] += 1
            return
        record = f"github:{home.lower()}/actions/runs/{run_id}/attempts/{attempt}"
        path = self.withhold("workflow of a suite run", record) if has_bare_name(path, read.bare) else path
        row = {
            "suite_run_id": f"ci-suite-run:{sha256(canonical([record, leg, read.slug]))}",
            "kind": "suite_run",
            "producer": PRODUCER,
            "repository_id": f"repo:{read.repository}",
            "revision": revision,
            "check": path if _WORKFLOW_PATH.fullmatch(path) else "",
            "outcome": outcome,
            "started_at": started,
            "record_ref": record,
        }
        node = self.node("suite-runs", {name: value for name, value in row.items() if value})
        self.lasting_edge("suite-run-ran-for", (node, self.repository(read)), record, source_revision=revision)

    # --- output -------------------------------------------------------------------

    def payloads(self) -> list[dict[str, Any]]:
        out = []
        for entity_type, held in [*self.nodes.items(), *self.edges.items()]:
            rows = [held[key] for key in sorted(held)]
            out += [
                {"entity_type": entity_type, "batch": rows[i : i + MAX_BATCH]} for i in range(0, len(rows), MAX_BATCH)
            ]
        return out

    def findings(self) -> list[dict[str, Any]]:
        """Per finding, the first and last of the supplied reads that state it, and what the last one says.

        ``confirmed``: the newest supplied read of its repository and source states it. Else ``unconfirmed``.
        """
        return [
            {
                "finding_id": finding_id,
                "first_observed_at": min(times),
                "last_observed_at": max(times),
                "last_stated": _STATES[times[max(times)]],
                "status": "confirmed" if max(times) == self.newest[self.place[finding_id]] else "unconfirmed",
            }
            for finding_id, times in sorted(self.stated.items())
        ]


def _lower(reads: Mapping[str, _Read], creators: Mapping[str, frozenset[str]], allowed: frozenset[str]) -> _Lowering:
    work = _Lowering(creators, allowed)
    for _, read in sorted(reads.items()):
        work.read(read)
    return work


def lower(
    documents: Iterable[Any], creators: Mapping[str, Iterable[str]] | None = None, allowed: Iterable[str] = ()
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """``(payloads, manifest)`` of the supplied reads.

    ``creators`` adds, per ``owner/name``, the login that publishes that repository's items when Core's own identity
    does not (a repository that runs its own night). It comes from the caller, never from an input.
    ``allowed`` holds the job names and the rule ids of a repository's own rulepack that may be written, each exactly as
    it would be written. Without it none is.
    """
    if isinstance(allowed, str) or any(isinstance(logins, str) for logins in (creators or {}).values()):
        raise LoweringError("one text stands where a list of texts belongs")  # it would be read as single letters
    reads = {read.digest: read for read in map(_Read, documents)}
    if not reads:
        raise LoweringError("no input")
    accepted = {name.lower(): frozenset(logins) for name, logins in (creators or {}).items()}
    listed = frozenset(allowed)
    work = _lower(reads, accepted, listed)
    unproven = set().union(*(read.denied | read.unproven for read in reads.values()))
    public = frozenset(set().union(*(r.public for r in reads.values())) - unproven | {r.slug for r in reads.values()})
    bare = bare_names(unproven.union(*(read.mentioned(work.accepted(read)) for read in reads.values())) - public)
    if unproven or bare:  # the first pass only asked: one missing proof holds for the whole run
        if {read.slug for read in reads.values()} & set().union(*(read.denied for read in reads.values())):
            raise LoweringError("an input's repository is not proven public by every read of this run")
        for read in reads.values():
            read.withheld, read.bare = frozenset(unproven - {read.slug}), bare  # its own answer admitted the read
        work = _lower(reads, accepted, listed)
    payloads = work.payloads()
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "producer": PRODUCER,
        "inputs": [
            {"repository": r.repository, "read_at": r.at, "sha256": r.digest}
            for r in sorted(reads.values(), key=lambda r: (r.slug, r.at, r.digest))
        ],
        "counts": {name: len(rows) for name, rows in [*work.nodes.items(), *work.edges.items()] if rows},
        "left_out": {what: count for what, count in sorted(work.left_out.items()) if count},
        "refused": dict(sorted(work.refused.items())),
        "findings": work.findings(),
        "retirement": NO_RETIREMENT,
        "content_sha256": sha256(canonical(payloads)),
    }
    require_public_names([payloads, manifest], public, bare)
    return payloads, manifest


def read_documents(path: Path) -> list[Any]:
    documents = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [d for d in documents if not (isinstance(d, dict) and set(d) == {"_l9_meta"})]


def _creators(values: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for value in values:
        repository, _, login = value.partition("=")
        if not _REPOSITORY.fullmatch(repository) or not login:
            raise LoweringError("--creator takes OWNER/NAME=LOGIN")
        out.setdefault(repository, []).append(login)
    return out


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    meta = {
        "l9_schema": 1,
        "origin": "engine-specific",
        "engine": "graph",
        "layer": ["test"],
        "tags": ["ci-findings", "l9-domain-intelligence-expansion-01"],
        "owner": "engine-team",
        "status": "active",
    }
    lines = [json.dumps({"_l9_meta": meta}), *(json.dumps(row, sort_keys=True, ensure_ascii=False) for row in rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lower recorded CI findings into sync batches")
    parser.add_argument("--reads", type=Path, required=True, help=f"JSON Lines of {READ_SCHEMA} documents")
    parser.add_argument("--out", type=Path, required=True, help="Directory for batches.jsonl and manifest.jsonl")
    parser.add_argument("--root", type=Path, default=Path(), help="Directory that --reads and --out stay under")
    parser.add_argument(
        "--creator",
        action="append",
        default=[],
        metavar="OWNER/NAME=LOGIN",
        help="Also accept this login's remediation items in this repository; repeat for more",
    )
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="TEXT",
        help="Write this job name, or rule id of a repository's own rulepack; exact text, repeat for more, default none",
    )
    args = parser.parse_args(argv)
    try:
        root = resolve_root(args.root)
        reads = resolve_existing_file_under_root(args.reads, root, option="--reads")
        out = resolve_under_root(args.out, root, option="--out")
        payloads, manifest = lower(read_documents(reads), _creators(args.creator), args.allow)
    except json.JSONDecodeError:
        print("refused: --reads is not JSON Lines", file=sys.stderr)
        return 1
    except (LoweringError, PathPolicyError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "batches.jsonl", payloads)
    _write(out / "manifest.jsonl", [manifest])
    print(json.dumps({name: manifest[name] for name in ("counts", "left_out", "refused", "content_sha256")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
