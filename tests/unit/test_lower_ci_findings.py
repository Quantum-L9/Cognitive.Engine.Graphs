"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci-findings, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-CIF: ``tools/lower_ci_findings.py`` keeps what the CI producers
published about public repositories, in their own words, and adds nothing to it.

Everything here is SYNTHETIC: invented owners, repositories, revisions and people, in the shape of GitHub's REST
answers and of the documents l9-ci-core writes.
"""

from __future__ import annotations

import copy
import hashlib
import json
import random
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import validate_native_bytes
from engine.sync.generator import normalize_relationship_rows
from tools import lower_ci_findings as ci

pytestmark = pytest.mark.unit

FACTS = Path(__file__).resolve().parents[1] / "fixtures/l9_facts/ci_findings"
PACK = FACTS / "l9-ci-facts" / "spec.yaml"
ALPHA, BETA, GAMMA = (f"synthetic-org/{name}" for name in ("alpha", "beta", "gamma"))
SHARED = "synthetic-org/shared-ci"
SHARED_WORKFLOW = f"workflow:{SHARED}/.github/workflows/build.yml"
OWN = ".github/workflows/nightly.yml"
NIGHT_1, NIGHT_2, NIGHT_3 = (f"2026-12-{day}T09:30:00Z" for day in (28, 29, 30))
REV = "a" * 40
SENTINEL = "SENTINEL-TEXT"
APP = ci.ITEM_CREATOR
LISTED = ("nightly / build", "lint", "synthetic.rule.one")  # what these tests let the caller allow to be written


def visible(repository: str, **body: Any) -> dict[str, Any]:
    answer = {"full_name": repository, "private": False, "visibility": "public", "default_branch": "main"}
    return {"repository": repository, "status": 200, "body": answer | body}


def read(repository: str, at: str = NIGHT_1, *public: str, **lists: Any) -> dict[str, Any]:
    answers = [visible(name) for name in (repository, SHARED, *public)]
    return {"schema": ci.READ_SCHEMA, "repository": repository, "read_at": at, "visibility": answers, **lists}


def run_item(
    repository: str,
    number: int,
    job: str = "nightly / build",
    *,
    source: str = "",
    path: str = OWN,
    key: str = "",
    **change: Any,
) -> dict[str, Any]:
    """An issue as ``remediation_items.py`` writes one for a failed job, and as GitHub answers it."""
    source = source or repository
    key = key or hashlib.sha256("\n".join((ci.ITEM_SCHEMA, "run", source.lower(), path, job)).encode()).hexdigest()
    body = [
        f"**Nightly** / **{job}** did not succeed.",
        "",
        "- Class: `step-failure`",
        f"- Workflow: `{source}` `{path}`",
        f"- Revision: `{REV}`",
        f"- Run: https://github.com/{source}/actions/runs/{number}/job/9",
        f"- Failed steps: `{SENTINEL}`",
        "",
        f"<!-- {ci.ITEM_SCHEMA} kind=run key={key} -->",
    ]
    issue = {"number": number, "state": "open", "state_reason": None, "user": {"login": APP}, "closed_by": None}
    issue |= {"title": SENTINEL, "body": "\n".join(body), "created_at": "2026-12-20T08:00:00Z"}
    return issue | {"html_url": f"https://github.com/{repository}/issues/{number}"} | change


def closed(issue: dict[str, Any], by: str = APP, reason: Any = "completed") -> dict[str, Any]:
    return issue | {"state": "closed", "state_reason": reason, "closed_by": {"login": by}}


def a_run(repository: str, run_id: int, *called: str, **change: Any) -> dict[str, Any]:
    names = [{"path": path, "sha": "c" * 40, "ref": "refs/tags/v1"} for path in called]
    run = {"id": run_id, "run_attempt": 1, "repository": {"full_name": repository}, "path": OWN}
    return run | {"run_started_at": "2026-12-28T08:00:00Z", "referenced_workflows": names} | change


def failing(
    repository: str, number: int, at: str = NIGHT_1, called: str = f"{SHARED}/.github/workflows/build.yml@v1"
) -> dict[str, Any]:
    """One repository whose nightly job, which a shared workflow owns, is failing."""
    return read(repository, at, items=[run_item(repository, number)], runs=[a_run(repository, number, called)])


def world(at: str = NIGHT_1) -> list[dict[str, Any]]:
    """AC-1: ``alpha`` and ``beta`` fail in one shared workflow, ``gamma`` in its own."""
    elsewhere = read(GAMMA, at, items=[run_item(GAMMA, 3, "lint")], runs=[a_run(GAMMA, 3)])
    return [failing(ALPHA, 1, at), failing(BETA, 2, at), elsewhere]


def alert(
    repository: str, number: int = 7, state: str = "open", category: str = "python", **change: Any
) -> dict[str, Any]:
    latest: dict[str, Any] = {"ref": "refs/heads/main", "category": f"l9-central/{category}", "commit_sha": REV}
    latest |= {"message": {"text": SENTINEL}, "location": {"path": f"{SENTINEL}.py", "start_line": 3}}
    answer = {"number": number, "state": state, "created_at": "2026-12-21T08:00:00Z", "most_recent_instance": latest}
    answer |= {"rule": {"id": "synthetic.rule.one", "description": SENTINEL}, "fixed_at": None}
    return answer | {"html_url": f"https://github.com/{repository}/security/code-scanning/{number}"} | change


def scan(repository: str, *categories: str, revision: str = REV, day: int = 28) -> dict[str, Any]:
    """What one sink leg that published ``categories`` leaves behind."""
    job: dict[str, Any] = {"name": f"Nightly {repository}", "conclusion": "failure"}
    job |= {"started_at": f"2026-12-{day}T08:47:00Z", "completed_at": f"2026-12-{day}T09:10:00Z"}
    job |= {"steps": [{"name": ci.UPLOAD_STEP, "conclusion": "success"}]}
    analyses = [
        {"id": n, "ref": "refs/heads/main", "commit_sha": revision, "category": f"l9-central/{name}", "error": ""}
        | {"created_at": f"2026-12-{day}T09:05:00Z"}
        for n, name in enumerate(categories, day * 100)
    ]
    rows = [{"id": "semgrep:language:python", "completed": True}, {"id": "semgrep:consumer:own", "completed": True}]
    aggregate = {"schema": ci.AGGREGATE_SCHEMA, "repository": repository, "revision": revision, "instances": rows}
    return {"job": job, "analyses": analyses, "aggregate": aggregate}


def receipt(repository: str, run_id: int = 50, **change: Any) -> dict[str, Any]:
    document: dict[str, Any] = {"schema": ci.RECEIPT_SCHEMA, "repository": repository, "run_id": run_id}
    document |= {"run_attempt": 1, "job": "suite", "matrix_id": "nightly-full-suite-x", "tested_revision": REV}
    document |= {"workflow_path": ".github/workflows/nightly-full-suite.yml", "verdict": {"result": "pass"}}
    return document | {"phases": [{"phase": "test", "output": SENTINEL}], "errors": [SENTINEL]} | change


def rows(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for payload in payloads if payload["entity_type"] == entity_type for row in payload["batch"]]


def findings(payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every payload but the observations, which each read leaves whatever it carries."""
    return [payload for payload in payloads if payload["entity_type"] != "ci-observations"]


def last(manifest: dict[str, Any]) -> list[str]:
    return [finding["last_stated"] for finding in manifest["findings"]]


# ── AC-1 ────────────────────────────────────────────────────────────────────


def test_a_shared_workflow_is_the_surface_of_exactly_the_failures_it_holds() -> None:
    payloads, manifest = ci.lower(world())
    assert last(manifest) == ["OPEN_AT"] * 3
    owner = {row["finding_id"]: row["repository_id"] for row in rows(payloads, "job-failures")}
    surfaces: dict[str, set[str]] = {}
    for row in rows(payloads, "job-failure-ran-in"):
        surfaces.setdefault(row["to_id"], set()).add(owner[row["from_id"]])
    own = {f"workflow:{name}/{OWN}": {f"repo:{name}"} for name in (ALPHA, BETA, GAMMA)}
    assert surfaces == own | {SHARED_WORKFLOW: {f"repo:{ALPHA}", f"repo:{BETA}"}}
    text = json.dumps([payloads, manifest]).lower()
    assert not [word for word in ("cause", "because", "reason", "due to") if word in text]


@pytest.mark.parametrize("called", [[], ["one", "two"]], ids=["none", "two"])
def test_a_called_workflow_that_the_run_does_not_name_alone_is_not_guessed(called: list[str]) -> None:
    names = [f"{SHARED}/.github/workflows/{name}.yml@v1" for name in called]
    document = read(ALPHA, items=[run_item(ALPHA, 1)], runs=[a_run(ALPHA, 1, *names)])
    payloads, manifest = ci.lower([document], allowed=LISTED)
    assert [row["to_id"] for row in rows(payloads, "job-failure-ran-in")] == [f"workflow:{ALPHA}/{OWN}"]
    assert manifest["left_out"] == {"called workflow not named by the run alone": 1}


def test_a_job_that_no_caller_names_is_in_no_called_workflow() -> None:
    run = a_run(ALPHA, 1, f"{SHARED}/.github/workflows/build.yml@v1")
    payloads, manifest = ci.lower([read(ALPHA, items=[run_item(ALPHA, 1, "build")], runs=[run])], allowed=["build"])
    assert [row["to_id"] for row in rows(payloads, "job-failure-ran-in")] == [f"workflow:{ALPHA}/{OWN}"]
    assert manifest["left_out"] == {}


def test_a_run_recorded_twice_with_different_content_names_no_called_workflow() -> None:
    runs = [a_run(ALPHA, 1, f"{SHARED}/.github/workflows/{name}.yml@v1") for name in ("one", "two")]
    payloads, manifest = ci.lower([read(ALPHA, items=[run_item(ALPHA, 1)], runs=runs)], allowed=LISTED)
    assert [row["to_id"] for row in rows(payloads, "job-failure-ran-in")] == [f"workflow:{ALPHA}/{OWN}"]
    assert manifest["left_out"] == {"called workflow not named by the run alone": 1}


def test_a_called_workflow_that_is_the_jobs_own_is_named_once_as_observed() -> None:
    payloads, _ = ci.lower([failing(ALPHA, 1, called=f"{ALPHA}/{OWN}@v1")])
    (row,) = rows(payloads, "job-failure-ran-in")
    assert (row["to_id"], row["assertion_status"]) == (f"workflow:{ALPHA}/{OWN}", "observed")


def test_what_the_key_proves_is_observed_and_what_the_run_suggests_is_inferred() -> None:
    payloads, _ = ci.lower([failing(ALPHA, 1)])
    by_target = {row["to_id"]: row for row in rows(payloads, "job-failure-ran-in")}
    assert by_target[f"workflow:{ALPHA}/{OWN}"]["assertion_status"] == "observed"
    inferred = by_target[SHARED_WORKFLOW]
    assert (inferred["assertion_status"], inferred["source_revision"]) == ("inferred", "git:" + "c" * 40)
    assert inferred["confidence"] < by_target[f"workflow:{ALPHA}/{OWN}"]["confidence"]


def test_a_leg_of_a_core_nightly_keeps_cores_key_and_workflow_wherever_it_ran() -> None:
    leg, sink = f"Nightly {ALPHA}", ".github/workflows/nightly-sink.yml"
    parts = (ci.ITEM_SCHEMA, "run", ci.CORE_REPOSITORY.lower(), sink, leg)
    key = hashlib.sha256("\n".join(parts).encode()).hexdigest()
    in_core = run_item(ALPHA, 4, leg, source=ci.CORE_REPOSITORY, path=sink)
    in_own_night = run_item(ALPHA, 4, f"night / {leg}", key=key)
    for issue in (in_core, in_own_night):
        payloads, _ = ci.lower([read(ALPHA, NIGHT_1, ci.CORE_REPOSITORY, items=[issue])], allowed=[leg])
        (finding,) = rows(payloads, "job-failures")
        assert (finding["item_key"], finding["check"]) == (key, leg)
        assert [r["to_id"] for r in rows(payloads, "job-failure-ran-in")] == [f"workflow:{ci.CORE_REPOSITORY}/{sink}"]


def test_a_body_that_does_not_reproduce_the_key_gives_no_job_name_and_no_workflow() -> None:
    payloads, manifest = ci.lower([read(ALPHA, items=[run_item(ALPHA, 1, key="d" * 64)])], allowed=LISTED)
    (finding,) = rows(payloads, "job-failures")
    assert finding["item_key"] == "d" * 64
    assert "check" not in finding
    assert not rows(payloads, "job-failure-ran-in")
    assert manifest["left_out"] == {"job name that does not reproduce its item's key": 1}


# ── AC-2, AC-4 ──────────────────────────────────────────────────────────────


def test_one_failure_on_two_nights_is_one_finding_with_its_first_and_last_observation() -> None:
    payloads, manifest = ci.lower([failing(ALPHA, 1, NIGHT_1), failing(ALPHA, 1, NIGHT_2)])
    (finding,) = rows(payloads, "job-failures")
    assert finding["item_key"] in run_item(ALPHA, 1)["body"]
    assert manifest["findings"] == [
        {
            "finding_id": finding["finding_id"],
            "first_observed_at": NIGHT_1,
            "last_observed_at": NIGHT_2,
            "last_stated": "OPEN_AT",
            "status": "confirmed",
        }
    ]
    assert len(rows(payloads, "job-failure-open-at")) == 2
    assert [r["opened_at"] for r in rows(payloads, "ci-records")] == ["2026-12-20T08:00:00Z"]


def full_reads() -> list[dict[str, Any]]:
    first = failing(ALPHA, 1) | {
        "alerts": [alert(ALPHA), alert(ALPHA, 8, category="gitleaks")],
        "scans": [scan(ALPHA, "python", "gitleaks")],
        "receipts": [receipt(ALPHA)],
    }
    first["runs"] = [*first["runs"], a_run(ALPHA, 50)]
    second = read(ALPHA, NIGHT_2, items=[closed(run_item(ALPHA, 1)), run_item(ALPHA, 5, "lint")])
    return [first, second, *world(NIGHT_2)[1:]]


def _shuffled(value: Any, chance: random.Random) -> Any:
    if isinstance(value, dict):
        entries = [(key, _shuffled(entry, chance)) for key, entry in value.items()]
        chance.shuffle(entries)
        return dict(entries)
    if isinstance(value, list):
        shuffled = [_shuffled(entry, chance) for entry in value]
        chance.shuffle(shuffled)
        return shuffled
    return value


def test_the_same_reads_in_any_order_or_twice_give_identical_facts() -> None:
    reads = full_reads()
    expected = ci.lower(reads, allowed=LISTED)
    assert ci.lower([*reads, *copy.deepcopy(reads)], allowed=LISTED) == expected
    for seed in range(5):
        assert ci.lower(_shuffled(reads, random.Random(seed)), allowed=LISTED) == expected


def test_an_older_night_does_not_replace_a_newer_one() -> None:
    old, new = failing(ALPHA, 1, NIGHT_1), read(ALPHA, NIGHT_2, items=[closed(run_item(ALPHA, 1))])
    assert last(ci.lower([new, old])[1]) == ["CLOSED_AT"]
    # Loaded apart and in either order, no row of one load changes a row of the other.
    (first, _), (second, _) = ci.lower([old], allowed=LISTED), ci.lower([new], allowed=LISTED)
    for entity_type, (_, key) in ci.NODE_TYPES.items():
        held = {row[key]: row for row in rows(first, entity_type)}
        for row in rows(second, entity_type):
            stored = held.get(row[key], {})
            assert all(row[name] == stored[name] for name in stored.keys() & row.keys())
    for entity_type in ci.EDGE_TYPES:
        held = {row["evidence_ref"]: row for row in rows(first, entity_type)}
        assert all(held.get(row["evidence_ref"], row) == row for row in rows(second, entity_type))


def test_two_reads_that_contradict_each_other_at_one_time_are_refused() -> None:
    reads = [failing(ALPHA, 1), read(ALPHA, items=[closed(run_item(ALPHA, 1))])]
    with pytest.raises(ci.LoweringError, match="different states of one finding at one time"):
        ci.lower(reads)


# ── AC-3 ────────────────────────────────────────────────────────────────────


def _fixed(category: str = "python", at: str = "2026-12-28T09:06:00Z") -> dict[str, Any]:
    return alert(ALPHA, state="fixed", category=category, fixed_at=at)


@pytest.mark.parametrize("category", ["python", "python/", "consumer-own", "gitleaks", "codeql-python"])
def test_a_fixed_alert_closes_on_a_complete_scan_and_names_its_revision(category: str) -> None:
    document = read(ALPHA, alerts=[_fixed(category)], scans=[scan(ALPHA, category, revision="b" * 40)])
    payloads, manifest = ci.lower([document])
    assert last(manifest) == ["CLOSED_AT"]
    (row,) = rows(payloads, "scanner-finding-closed-at")
    assert row["source_revision"] == "git:" + "b" * 40
    assert row["source_ref"] == f"github:{ALPHA}/code-scanning/analyses/2800"


BROKEN: dict[str, tuple[tuple[str | int, ...], Any]] = {  # where in the scan, and what stands there instead
    "another category": (("analyses", 0, "category"), "l9-central/gitleaks"),
    "upload failed": (("job", "steps", 0, "conclusion"), "failure"),
    "upload skipped": (("job", "steps", 0, "conclusion"), "skipped"),
    "upload step absent": (("job", "steps"), []),
    "leg of another repository": (("job", "name"), f"Nightly {BETA}"),
    "job not finished": (("job", "completed_at"), None),
    "job ended after the read": (("job", "completed_at"), "2026-12-28T10:00:00Z"),
    "analysis with an error": (("analyses", 0, "error"), "synthetic"),
    "analysis that says nothing about errors": (("analyses", 0, "error"), None),
    "analysis of another branch": (("analyses", 0, "ref"), "refs/pull/3/merge"),
    "analysis of another job": (("analyses", 0, "created_at"), "2026-12-28T07:00:00Z"),
    "instance did not conclude": (("aggregate", "instances", 0, "completed"), False),
    "instance not accounted for": (("aggregate", "instances"), []),
    "no aggregate": (("aggregate",), None),
    "aggregate of another revision": (("aggregate", "revision"), "e" * 40),
    "aggregate of another repository": (("aggregate", "repository"), BETA),
    "aggregate of another schema": (("aggregate", "schema"), "l9.core-instance-aggregate/v9"),
    "analysis without a time": (("analyses", 0, "created_at"), None),
}


@pytest.mark.parametrize("change", ["missing", *BROKEN])
def test_an_incomplete_failed_or_missing_scan_closes_nothing(change: str) -> None:
    scans = []
    if change != "missing":
        scans = [scan(ALPHA, "python")]
        (*path, end), value = BROKEN[change]
        place: Any = scans[0]
        for step in path:
            place = place[step]
        place[end] = value
    before = read(ALPHA, "2026-12-27T09:30:00Z", alerts=[alert(ALPHA)])
    payloads, manifest = ci.lower([before, read(ALPHA, alerts=[_fixed()], scans=scans)], allowed=LISTED)
    assert last(manifest) == ["OPEN_AT"]
    assert not rows(payloads, "scanner-finding-closed-at")
    assert manifest["left_out"] == {"fixed alert without a complete scan": 1}


def test_an_alert_that_a_later_incomplete_upload_marked_fixed_is_not_closed() -> None:
    """The complete scan ended before the fix, so it is not what says that the finding is gone."""
    document = read(ALPHA, NIGHT_2, alerts=[_fixed(at="2026-12-29T09:06:00Z")], scans=[scan(ALPHA, "python")])
    assert ci.lower([document])[1]["findings"] == []


def test_audit_a_later_failed_analysis_of_the_category_leaves_the_fix_unproven() -> None:
    """The alert turned fixed after an analysis that failed, not after the complete one before it."""
    held = scan(ALPHA, "python")
    failed = {"id": 2899, "created_at": "2026-12-28T09:07:00Z", "error": "synthetic"}
    held["analyses"].append(held["analyses"][0] | failed)
    document = read(ALPHA, alerts=[_fixed(at="2026-12-28T09:08:00Z")], scans=[held])
    payloads, _ = ci.lower([document])
    assert not rows(payloads, "scanner-finding-closed-at")


def test_an_alert_or_item_that_a_later_read_does_not_carry_stays_as_last_stated() -> None:
    first = read(ALPHA, items=[run_item(ALPHA, 1)], alerts=[alert(ALPHA)])
    nothing = read(ALPHA, NIGHT_2, items=[], alerts=[], scans=[scan(ALPHA, "python", day=29)])
    payloads, manifest = ci.lower([first, nothing])
    assert last(manifest) == ["OPEN_AT", "OPEN_AT"]
    assert {finding["last_observed_at"] for finding in manifest["findings"]} == {NIGHT_1}
    assert {finding["status"] for finding in manifest["findings"]} == {"unconfirmed"}
    # Both reads left an observation per source, so the graph can tell the same.
    seen = sorted((row["source"], row["observed_at"]) for row in rows(payloads, "ci-observations"))
    assert seen == [(source, at) for source in ("code-scanning", "remediation-items") for at in (NIGHT_1, NIGHT_2)]
    assert not [row for payload in payloads for row in payload["batch"] if "op" in row]


@pytest.mark.parametrize(("by", "why"), [("someone", "completed"), (APP, "duplicate"), (APP, None)])
def test_an_item_closed_outside_its_producers_rule_is_not_closed(by: str, why: str | None) -> None:
    after = read(ALPHA, NIGHT_2, items=[closed(run_item(ALPHA, 1), by, why)])
    _, manifest = ci.lower([failing(ALPHA, 1), after])
    assert last(manifest) == ["OPEN_AT"]
    assert manifest["left_out"]["item closed outside its producer's rule"] == 1


def test_a_read_that_did_not_ask_a_source_says_nothing_about_its_findings() -> None:
    _, manifest = ci.lower([failing(ALPHA, 1), read(ALPHA, NIGHT_2, alerts=[])])
    assert [finding["status"] for finding in manifest["findings"]] == ["confirmed"]


def test_the_newest_complete_analysis_until_the_fix_is_the_proof() -> None:
    scans = [scan(ALPHA, "python", revision=letter * 40, day=day) for letter, day in (("b", 28), ("c", 29), ("d", 30))]
    document = read(ALPHA, "2026-12-31T09:30:00Z", alerts=[_fixed(at="2026-12-29T09:06:00Z")], scans=scans)
    (row,) = rows(ci.lower([document])[0], "scanner-finding-closed-at")
    assert row["source_revision"] == "git:" + "c" * 40


@pytest.mark.parametrize("change", [{"error": "synthetic"}, {"commit_sha": "e" * 40}], ids=["failed", "incomplete"])
def test_an_unproven_analysis_between_the_complete_one_and_the_fix_closes_nothing(change: dict[str, str]) -> None:
    held = scan(ALPHA, "python")
    between = held["analyses"][0] | {"id": 2801, "created_at": "2026-12-28T09:07:00Z"} | change
    held["analyses"] = [*held["analyses"], between]
    before = read(ALPHA, "2026-12-27T09:30:00Z", alerts=[alert(ALPHA)])
    after = read(ALPHA, alerts=[_fixed(at="2026-12-28T09:08:00Z")], scans=[held])
    assert last(ci.lower([before, after])[1]) == ["OPEN_AT"]
    # The same upload after the fix did not turn it to fixed.
    earlier = read(ALPHA, alerts=[_fixed()], scans=[held])
    assert last(ci.lower([before, earlier])[1]) == ["CLOSED_AT"]


@pytest.mark.parametrize("day", [28, 29], ids=["own leg first", "own leg last"])
def test_an_analysis_that_stands_beside_two_legs_is_proven_by_its_own(day: int) -> None:
    first, second = scan(ALPHA, "python"), scan(ALPHA, "python", day=29)
    every = [*first["analyses"], *second["analyses"]]
    scans = [first | {"analyses": every}, second | {"analyses": every}]
    document = read(ALPHA, NIGHT_2, alerts=[_fixed(at=f"2026-12-{day}T09:06:00Z")], scans=scans)
    assert last(ci.lower([document])[1]) == ["CLOSED_AT"]


def test_what_the_producer_sets_aside_is_neither_open_nor_closed() -> None:
    items = [closed(run_item(ALPHA, 1), reason="not_planned")]
    _, manifest = ci.lower([read(ALPHA, items=items, alerts=[alert(ALPHA, state="dismissed")])])
    assert last(manifest) == ["SET_ASIDE_AT", "SET_ASIDE_AT"]


def test_a_finding_that_comes_back_is_the_same_finding_and_open() -> None:
    middle = read(ALPHA, NIGHT_2, items=[closed(run_item(ALPHA, 1))])
    payloads, manifest = ci.lower([failing(ALPHA, 1, NIGHT_3), middle, failing(ALPHA, 1)])
    assert last(manifest) == ["OPEN_AT"]
    assert len(rows(payloads, "job-failures")) == 1


# ── AC-5, AC-6 ──────────────────────────────────────────────────────────────


def test_an_assurance_verdict_is_accepted_left_out_and_counted() -> None:
    plain = full_reads()[0]
    carrying = copy.deepcopy(plain)
    carrying["assurance"] = [{"verdict": "indeterminate"}, {"verdict": "fail"}]
    carrying["receipts"][0]["assurance_decision"] = {"verdict": "ASSURED-SENTINEL"}
    carrying["runs"].append({"schema": "l9.core-nightly-shadow/v1", "verdict": "ASSURED-SENTINEL"})
    expected, clean = ci.lower([plain])
    payloads, manifest = ci.lower([carrying])
    assert payloads == expected
    assert manifest["left_out"] == clean["left_out"] | {"assurance verdict": 4}
    assert "ASSURED-SENTINEL" not in json.dumps([payloads, manifest])


def test_an_assurance_document_is_known_by_its_schema_alone() -> None:
    plain = full_reads()[0]
    carrying = copy.deepcopy(plain)
    carrying["receipts"][0]["decision"] = {"schema": "l9.assurance.decision/v1", "verdict": "pass"}
    payloads, manifest = ci.lower([carrying])
    assert payloads == ci.lower([plain])[0]
    assert manifest["left_out"]["assurance verdict"] == 1


ALLOWED = {
    "repository_id", "observation_id", "observed_at", "source", "workflow_id", "kind", "path", "record_ref",
    "opened_at", "finding_id", "producer", "instance", "rule_id", "item_key", "check", "suite_run_id", "revision",
    "outcome", "started_at",
}  # fmt: skip


def test_no_text_of_a_finding_becomes_a_property() -> None:
    payloads, manifest = ci.lower(full_reads(), allowed=LISTED)
    assert SENTINEL not in json.dumps([payloads, manifest])
    for entity_type in ci.NODE_TYPES:
        assert rows(payloads, entity_type)
        for row in rows(payloads, entity_type):
            assert set(row) <= ALLOWED
            assert all(isinstance(value, str) for value in row.values())


# ── AC-7 ────────────────────────────────────────────────────────────────────

HIDDEN = "synthetic-org/hidden-client"


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {"repository": HIDDEN, "status": 404, "body": {"message": "Not Found"}},
        visible(HIDDEN, private=True, visibility="private"),
        visible(HIDDEN, visibility="internal"),
        visible(HIDDEN, private=None),
        visible(HIDDEN) | {"status": 301},
        visible(HIDDEN, full_name="synthetic-org/renamed"),
    ],
    ids=["no answer", "not found", "private", "internal", "no private field", "moved", "another name"],
)
def test_a_repository_not_proven_public_is_refused_without_its_name(
    answer: dict[str, Any] | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = failing(HIDDEN, 1) | {"visibility": [answer] if answer else []}
    (tmp_path / "reads.jsonl").write_text(json.dumps(document) + "\n", encoding="utf-8")
    assert ci.main(["--root", str(tmp_path), "--reads", "reads.jsonl", "--out", "out"]) == 1
    printed = "".join(capsys.readouterr())
    assert "not proven public" in printed
    assert "hidden" not in printed
    assert not (tmp_path / "out").exists()


def test_one_answer_that_denies_it_wins_over_one_that_proves_it() -> None:
    document = failing(HIDDEN, 1)
    document["visibility"].append({"repository": HIDDEN, "status": 404, "body": {}})
    with pytest.raises(ci.LoweringError, match="not proven public"):
        ci.lower([document])


@pytest.mark.parametrize("state", ["open", "closed"])
@pytest.mark.parametrize(
    "job", [f"Compare {HIDDEN}", "build (linux/amd64)", "see https://example.invalid/other-org/hidden-client"]
)
def test_a_job_name_with_an_unproven_pair_is_withheld_and_stops_nothing(job: str, state: str) -> None:
    issue = run_item(ALPHA, 1, job)
    first = read(ALPHA, items=[closed(issue) if state == "closed" else issue])
    payloads, manifest = ci.lower([first, failing(BETA, 2)], allowed=[job, *LISTED])
    findings_of = {row["repository_id"]: row for row in rows(payloads, "job-failures")}
    withheld = findings_of[f"repo:{ALPHA}"]
    assert withheld["item_key"] in issue["body"]
    assert "check" not in withheld
    assert findings_of[f"repo:{BETA}"]["check"] == "nightly / build"
    assert sorted(last(manifest)) == sorted(["CLOSED_AT" if state == "closed" else "OPEN_AT", "OPEN_AT"])
    assert manifest["left_out"] == {"job name withheld": 1}
    said = json.dumps([payloads, manifest])
    assert not [word for word in ("hidden", "linux", "amd64") if word in said]


@pytest.mark.parametrize("core_leg", [True, False])
def test_audit_a_leg_of_a_hidden_repository_of_another_owner_keeps_no_name(core_leg: bool) -> None:
    """Core reads any owner at the end of a leg's name (``LEG``), so no answer about that owner is needed to see it."""
    leg = f"{'Nightly' if core_leg else 'build'} other-org/hidden-client"
    where = {"source": ci.CORE_REPOSITORY, "path": ci.CORE_LEGS["Nightly "]} if core_leg else {}
    document = read(ALPHA, NIGHT_1, ci.CORE_REPOSITORY, items=[run_item(ALPHA, 1, leg, **where)])
    try:
        said = json.dumps(ci.lower([document], allowed=[leg]))
    except ci.LoweringError as refusal:
        said = str(refusal)
    assert "hidden" not in said


def test_audit_a_core_leg_that_does_not_reproduce_the_key_gives_no_name_and_no_workflow() -> None:
    document = read(ALPHA, NIGHT_1, ci.CORE_REPOSITORY, items=[run_item(ALPHA, 1, f"Nightly {ALPHA}")])
    payloads, _ = ci.lower([document], allowed=[f"Nightly {ALPHA}"])
    assert "check" not in rows(payloads, "job-failures")[0]
    assert not rows(payloads, "job-failure-ran-in")


@pytest.mark.parametrize("answer", [[], [visible(HIDDEN, private=True, visibility="private")]], ids=["none", "private"])
def test_audit_a_name_withheld_in_one_read_is_not_written_from_another(answer: list[dict[str, Any]]) -> None:
    """The repository was public on the first night. The run that withholds its name must not write it all the same."""
    items = [run_item(ALPHA, 1, f"Compare {HIDDEN}")]
    before, after = read(ALPHA, NIGHT_1, HIDDEN, items=items), read(ALPHA, NIGHT_2, items=items)
    after["visibility"] += answer
    try:
        said = json.dumps(ci.lower([before, after], allowed=[f"Compare {HIDDEN}"]))
    except ci.LoweringError as refusal:
        said = str(refusal)
    assert "hidden" not in said


DENIED = visible(HIDDEN, private=True, visibility="private")


@pytest.mark.parametrize("later", ["open", "closed", "closed by hand", "another item", "no item"])
@pytest.mark.parametrize("newest_first", [True, False])
def test_what_one_read_cannot_prove_public_no_read_of_the_run_names(later: str, newest_first: bool) -> None:
    called = f"{HIDDEN}/.github/workflows/x.yml@v1"
    items = [run_item(ALPHA, 1, f"Compare {HIDDEN}"), run_item(ALPHA, 2)]
    lists: dict[str, Any] = {"items": items, "runs": [a_run(ALPHA, 2, called)]}
    before, after = read(ALPHA, NIGHT_1, HIDDEN, **lists), read(ALPHA, NIGHT_2, **lists)
    if later.startswith("closed"):
        after["items"] = [closed(items[0], "someone" if later == "closed by hand" else APP), items[1]]
    elif later == "another item":
        after = read(BETA, NIGHT_2, items=[run_item(BETA, 3, f"Scan {HIDDEN}")], runs=lists["runs"])
        after["visibility"].append(DENIED)
    elif later == "no item":
        after = read(BETA, NIGHT_2, items=[]) | {"visibility": [visible(BETA), DENIED]}
    listed = [f"Compare {HIDDEN}", f"Scan {HIDDEN}", *LISTED]
    assert f"Compare {HIDDEN}" in json.dumps(ci.lower([before], allowed=listed))
    payloads, manifest = ci.lower([after, before] if newest_first else [before, after], allowed=listed)
    assert "hidden" not in json.dumps([payloads, manifest])
    assert manifest["left_out"]["job name withheld"] == (2 if later == "another item" else 1)  # once per item
    kept = {row["item_key"]: row for row in rows(payloads, "job-failures")}
    assert sum("check" not in row for row in kept.values()) == manifest["left_out"]["job name withheld"]
    assert len(kept) == (3 if later == "another item" else 2)


def test_a_repository_that_another_read_of_the_run_denies_is_refused_without_its_name() -> None:
    before = read(HIDDEN, NIGHT_1, items=[run_item(HIDDEN, 1)])
    after = read(ALPHA, NIGHT_2, items=[])
    ci.lower([before, after])
    after["visibility"].append(DENIED)
    with pytest.raises(ci.LoweringError, match="not proven public") as refusal:
        ci.lower([before, after])
    assert "hidden" not in str(refusal.value)


@pytest.mark.parametrize("answer", [[], [DENIED]], ids=["none", "private"])
def test_audit_a_run_of_a_hidden_repository_is_no_source_reference(answer: list[dict[str, Any]]) -> None:
    """The job ran in a hidden repository and called a public workflow: the run's address holds the hidden name."""
    called = f"{SHARED}/.github/workflows/build.yml@v1"
    document = read(ALPHA, items=[run_item(ALPHA, 1, source=HIDDEN)], runs=[a_run(HIDDEN, 1, called)])
    document["visibility"] += answer
    try:
        said = json.dumps(ci.lower([document]))
    except ci.LoweringError as refusal:
        said = str(refusal)
    assert "hidden" not in said


def test_a_called_workflow_of_a_hidden_repository_is_left_out_without_the_name() -> None:
    payloads, manifest = ci.lower([failing(ALPHA, 1, called=f"{HIDDEN}/.github/workflows/x.yml@v1")], allowed=LISTED)
    assert "hidden" not in json.dumps([payloads, manifest])
    assert manifest["left_out"] == {"workflow of a repository not proven public": 1}


# ── AC-10 ───────────────────────────────────────────────────────────────────


def test_an_item_with_a_valid_marker_and_the_wrong_creator_is_refused() -> None:
    forged = run_item(ALPHA, 2, f"Compare {HIDDEN}", user={"login": "someone"})
    payloads, manifest = ci.lower([read(ALPHA, items=[run_item(ALPHA, 1), forged])])
    assert len(rows(payloads, "job-failures")) == 1
    assert manifest["refused"] == {"remediation item of another creator": 1}


def test_another_creator_is_accepted_only_where_the_caller_names_it() -> None:
    login = "github-actions[bot]"
    documents = [read(name, items=[run_item(name, 1, user={"login": login})]) for name in (ALPHA, BETA)]
    payloads, manifest = ci.lower(documents, {ALPHA: [login]})
    assert [row["repository_id"] for row in rows(payloads, "job-failures")] == [f"repo:{ALPHA}"]
    assert manifest["refused"] == {"remediation item of another creator": 1}


def test_the_three_kinds_stay_three_kinds() -> None:
    payloads, manifest = ci.lower([full_reads()[0]])
    kinds = {
        name: {r["kind"] for r in rows(payloads, name)} for name in ("scanner-findings", "job-failures", "suite-runs")
    }
    assert kinds == {
        "scanner-findings": {"scanner_finding"},
        "job-failures": {"failing_job"},
        "suite-runs": {"suite_run"},
    }
    (suite,) = rows(payloads, "suite-runs")
    assert (suite["outcome"], suite["revision"]) == ("pass", f"git:{REV}")
    # A suite that passed says nothing about the job that is failing.
    assert last(manifest) == ["OPEN_AT"] * 3


def test_a_receipt_whose_run_is_in_a_hidden_repository_is_left_out_without_the_name() -> None:
    document = read(ALPHA, receipts=[receipt(ALPHA)], runs=[a_run(HIDDEN, 50)])
    payloads, manifest = ci.lower([document])
    assert not payloads
    assert manifest["left_out"] == {"receipt without its run": 1}
    assert "hidden" not in json.dumps(manifest)


@pytest.mark.parametrize("category", ["codeql-actions", "biome"])
def test_a_rule_of_a_central_scanner_may_look_like_a_repository(category: str) -> None:
    rule = {"rule": {"id": "actions/code-injection/medium"}}
    (finding,) = rows(ci.lower([read(ALPHA, alerts=[alert(ALPHA, category=category, **rule)])])[0], "scanner-findings")
    assert finding["rule_id"] == "actions/code-injection/medium"


def test_a_rule_of_a_repositorys_own_rulepack_names_no_hidden_repository() -> None:
    document = read(ALPHA, alerts=[alert(ALPHA, category="consumer-own", rule={"id": "other-org/hidden-client"})])
    with pytest.raises(ci.LoweringError, match="not proven public") as refusal:
        ci.lower([document])
    assert "hidden" not in str(refusal.value)


def test_a_security_item_is_counted_and_not_lowered_beside_the_alerts_it_groups() -> None:
    issue = run_item(ALPHA, 1)
    issue["body"] = issue["body"].replace("kind=run", "kind=security")
    payloads, manifest = ci.lower([read(ALPHA, items=[issue])])
    assert not findings(payloads)
    assert manifest["left_out"] == {"item of kind security": 1}


def test_the_newest_issue_of_one_key_wins_as_it_does_at_the_producer() -> None:
    items = [run_item(ALPHA, 9), closed(run_item(ALPHA, 10))]
    _, manifest = ci.lower([read(ALPHA, items=items)], allowed=LISTED)
    assert last(manifest) == ["CLOSED_AT"]
    assert manifest["left_out"] == {"older issue of one item": 1}


def test_a_second_issue_of_one_key_on_a_later_night_is_a_second_record_of_one_finding() -> None:
    payloads, manifest = ci.lower([failing(ALPHA, 1), failing(ALPHA, 9, NIGHT_2)])
    assert last(manifest) == ["OPEN_AT"]
    assert len(rows(payloads, "ci-records")) == 2
    assert len(rows(payloads, "job-failure-found-in")) == 1


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"schema": "l9.core-analyze-receipt/v9"}, "receipt of another schema"),
        ({"repository": BETA}, "receipt of another repository"),
        ({"run_attempt": 2}, "receipt without its run"),
        ({"tested_revision": None}, "receipt without a revision, result or leg"),
        ({"verdict": {"result": "splendid"}}, "receipt without a revision, result or leg"),
    ],
)
def test_a_receipt_that_binds_no_run_and_revision_is_left_out(change: dict[str, Any], why: str) -> None:
    document = read(ALPHA, receipts=[receipt(ALPHA) | change], runs=[a_run(ALPHA, 50)])
    payloads, manifest = ci.lower([document])
    assert not payloads
    assert manifest["left_out"] == {why: 1}


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (
            {"most_recent_instance": {"ref": "refs/heads/main", "category": "/language:python"}},
            "alert outside the sink's categories",
        ),
        (
            {"most_recent_instance": {"ref": "refs/heads/topic", "category": "l9-central/python"}},
            "alert outside the default branch",
        ),
        ({"html_url": f"https://github.com/{BETA}/security/code-scanning/7"}, "alert of no known place"),
        ({"state": None}, "alert in an unknown state"),
    ],
)
def test_an_alert_that_is_not_the_sinks_statement_is_left_out(change: dict[str, Any], why: str) -> None:
    payloads, manifest = ci.lower([read(ALPHA, alerts=[alert(ALPHA) | change])])
    assert not findings(payloads)
    assert manifest["left_out"] == {why: 1}


# ── the contract with the engine, and the command line ──────────────────────


def test_every_batch_has_an_endpoint_of_the_pack_and_every_edge_row_is_admitted() -> None:
    spec = validate_native_bytes(PACK.read_bytes(), "l9-ci-facts", complete=True)
    endpoints = {endpoint.path.rsplit("/", 1)[1]: endpoint for endpoint in spec.sync.endpoints}
    for name, (label, key) in ci.NODE_TYPES.items():
        assert (endpoints[name].targetnode, endpoints[name].idproperty) == (label, key)
    for name, (source, edge, target) in ci.EDGE_TYPES.items():
        declared = endpoints[name]
        assert (declared.fromnode, declared.targetedge, declared.tonode) == (source, edge, target)
    assert set(endpoints) == {*ci.NODE_TYPES, *ci.EDGE_TYPES}
    properties = {node.label: {p.name for p in node.properties} for node in spec.ontology.nodes}
    payloads, _ = ci.lower(full_reads(), allowed=LISTED)
    for payload in payloads:
        name = payload["entity_type"]
        if name in ci.EDGE_TYPES:
            assert len(normalize_relationship_rows(payload["batch"])) == len(payload["batch"])
        else:
            assert all(set(row) <= properties[ci.NODE_TYPES[name][0]] for row in payload["batch"])


def test_the_longest_names_github_allows_fit_the_row_contract() -> None:
    long = "o" * 39 + "/" + "r" * 100
    document = failing(long, 1) | {"alerts": [alert(long)], "receipts": [receipt(long, 1)]}
    payloads, _ = ci.lower([document])
    for payload in payloads:
        if payload["entity_type"] in ci.EDGE_TYPES:
            normalize_relationship_rows(payload["batch"])


def test_the_command_writes_the_batches_and_a_manifest(tmp_path: Path) -> None:
    lines = [json.dumps({"_l9_meta": {}}), *map(json.dumps, world())]
    (tmp_path / "reads.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert ci.main(["--root", str(tmp_path), "--reads", "reads.jsonl", "--out", "out"]) == 0
    payloads, manifest = ci.lower(world())
    assert ci.read_documents(tmp_path / "out/batches.jsonl") == payloads
    assert ci.read_documents(tmp_path / "out/manifest.jsonl") == [manifest]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema": "other/v1"}, "is not a"),
        ({"extra": 1}, "does not know"),
        ({"read_at": "2026-12-28T09:30:00"}, "UTC offset"),
        ({"read_at": "yesterday"}, "ISO-8601"),
        ({"items": {}}, "is not a list"),
    ],
)
def test_a_document_of_another_shape_is_refused(change: dict[str, Any], message: str) -> None:
    document = read(ALPHA) | change
    with pytest.raises(ci.LoweringError, match=message):
        ci.lower([document])


@pytest.mark.parametrize(
    "job",
    [
        "Scan other-org/hidden-client",
        "build (other-org/hidden-client, 3.12)",
        "clone git@example.invalid:other-org/hidden-client",
        "scan _other-org/hidden-client",
    ],
)
def test_a_job_name_that_names_a_hidden_repository_of_an_unknown_owner_is_withheld(job: str) -> None:
    document = read(ALPHA, items=[run_item(ALPHA, 1, job)])
    payloads, manifest = ci.lower([document], allowed=[job])
    assert "hidden" not in json.dumps([payloads, manifest])
    assert manifest["left_out"] == {"job name withheld": 1}
    proven = document | {"visibility": [*document["visibility"], visible("other-org/hidden-client")]}
    assert [row["check"] for row in rows(ci.lower([proven], allowed=[job])[0], "job-failures")] == [job]
