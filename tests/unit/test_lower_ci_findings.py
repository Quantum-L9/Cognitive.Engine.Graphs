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
    assert surfaces.pop(SHARED_WORKFLOW) == {f"repo:{ALPHA}", f"repo:{BETA}"}
    assert surfaces == {f"workflow:{name}/{OWN}": {f"repo:{name}"} for name in (ALPHA, BETA, GAMMA)}
    text = json.dumps([payloads, manifest]).lower()
    assert not [word for word in ("cause", "because", "reason", "due to") if word in text]


@pytest.mark.parametrize("called", [[], ["one", "two"]], ids=["none", "two"])
def test_a_called_workflow_that_the_run_does_not_name_alone_is_not_guessed(called: list[str]) -> None:
    names = [f"{SHARED}/.github/workflows/{name}.yml@v1" for name in called]
    document = read(ALPHA, items=[run_item(ALPHA, 1)], runs=[a_run(ALPHA, 1, *names)])
    payloads, manifest = ci.lower([document])
    assert [row["to_id"] for row in rows(payloads, "job-failure-ran-in")] == [f"workflow:{ALPHA}/{OWN}"]
    assert manifest["left_out"] == {"called workflow not named by the run alone": 1}


def test_a_job_that_no_caller_names_is_in_no_called_workflow() -> None:
    run = a_run(ALPHA, 1, f"{SHARED}/.github/workflows/build.yml@v1")
    payloads, manifest = ci.lower([read(ALPHA, items=[run_item(ALPHA, 1, "build")], runs=[run])])
    assert [row["to_id"] for row in rows(payloads, "job-failure-ran-in")] == [f"workflow:{ALPHA}/{OWN}"]
    assert manifest["left_out"] == {}


def test_a_run_recorded_twice_with_different_content_names_no_called_workflow() -> None:
    runs = [a_run(ALPHA, 1, f"{SHARED}/.github/workflows/{name}.yml@v1") for name in ("one", "two")]
    payloads, manifest = ci.lower([read(ALPHA, items=[run_item(ALPHA, 1)], runs=runs)])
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
        payloads, _ = ci.lower([read(ALPHA, NIGHT_1, ci.CORE_REPOSITORY, items=[issue])])
        (finding,) = rows(payloads, "job-failures")
        assert (finding["item_key"], finding["check"]) == (key, leg)
        assert [r["to_id"] for r in rows(payloads, "job-failure-ran-in")] == [f"workflow:{ci.CORE_REPOSITORY}/{sink}"]


def test_a_body_that_does_not_reproduce_the_key_gives_no_job_name_and_no_workflow() -> None:
    payloads, manifest = ci.lower([read(ALPHA, items=[run_item(ALPHA, 1, key="d" * 64)])])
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
    first = failing(ALPHA, 1)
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
    expected = ci.lower(reads)
    assert ci.lower([*reads, *copy.deepcopy(reads)]) == expected
    for seed in range(5):
        assert ci.lower(_shuffled(reads, random.Random(seed))) == expected


def test_an_older_night_does_not_replace_a_newer_one() -> None:
    old, new = failing(ALPHA, 1, NIGHT_1), read(ALPHA, NIGHT_2, items=[closed(run_item(ALPHA, 1))])
    assert last(ci.lower([new, old])[1]) == ["CLOSED_AT"]
    # Loaded apart and in either order, no row of one load changes a row of the other.
    (first, _), (second, _) = ci.lower([old]), ci.lower([new])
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


def test_an_item_that_a_later_read_does_not_carry_stays_as_last_stated() -> None:
    first = read(ALPHA, items=[run_item(ALPHA, 1)])
    nothing = read(ALPHA, NIGHT_2, items=[])
    payloads, manifest = ci.lower([first, nothing])
    assert last(manifest) == ["OPEN_AT"]
    assert {finding["last_observed_at"] for finding in manifest["findings"]} == {NIGHT_1}
    assert {finding["status"] for finding in manifest["findings"]} == {"unconfirmed"}
    # Both reads left an observation, so the graph can tell the same.
    assert sorted(row["observed_at"] for row in rows(payloads, "ci-observations")) == [NIGHT_1, NIGHT_2]
    assert not [row for payload in payloads for row in payload["batch"] if "op" in row]


@pytest.mark.parametrize(("by", "why"), [("someone", "completed"), (APP, "duplicate"), (APP, None)])
def test_an_item_closed_outside_its_producers_rule_is_not_closed(by: str, why: str | None) -> None:
    after = read(ALPHA, NIGHT_2, items=[closed(run_item(ALPHA, 1), by, why)])
    _, manifest = ci.lower([failing(ALPHA, 1), after])
    assert last(manifest) == ["OPEN_AT"]
    assert manifest["left_out"]["item closed outside its producer's rule"] == 1


def test_what_the_producer_sets_aside_is_neither_open_nor_closed() -> None:
    items = [closed(run_item(ALPHA, 1), reason="not_planned")]
    _, manifest = ci.lower([read(ALPHA, items=items)])
    assert last(manifest) == ["SET_ASIDE_AT"]


def test_a_finding_that_comes_back_is_the_same_finding_and_open() -> None:
    middle = read(ALPHA, NIGHT_2, items=[closed(run_item(ALPHA, 1))])
    payloads, manifest = ci.lower([failing(ALPHA, 1, NIGHT_3), middle, failing(ALPHA, 1)])
    assert last(manifest) == ["OPEN_AT"]
    assert len(rows(payloads, "job-failures")) == 1


# ── AC-5, AC-6 ──────────────────────────────────────────────────────────────


ALLOWED = {
    "repository_id", "observation_id", "observed_at", "source", "workflow_id", "kind", "path", "record_ref",
    "opened_at", "finding_id", "producer", "item_key", "check",
}  # fmt: skip


def test_no_text_of_a_finding_becomes_a_property() -> None:
    payloads, manifest = ci.lower(full_reads())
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


def test_a_job_name_that_names_a_hidden_repository_is_refused_without_the_name() -> None:
    document = read(ALPHA, items=[run_item(ALPHA, 1, f"Compare {HIDDEN}")])
    with pytest.raises(ci.LoweringError, match="not proven public") as refusal:
        ci.lower([document])
    assert "hidden" not in str(refusal.value)


@pytest.mark.parametrize("core_leg", [True, False])
def test_audit_a_leg_of_a_hidden_repository_of_another_owner_keeps_no_name(core_leg: bool) -> None:
    """Core reads any owner at the end of a leg's name (``LEG``), so no answer about that owner is needed to see it."""
    leg = f"{'Nightly' if core_leg else 'build'} other-org/hidden-client"
    where = {"source": ci.CORE_REPOSITORY, "path": ci.CORE_LEGS["Nightly "]} if core_leg else {}
    document = read(ALPHA, NIGHT_1, ci.CORE_REPOSITORY, items=[run_item(ALPHA, 1, leg, **where)])
    try:
        said = json.dumps(ci.lower([document]))
    except ci.LoweringError as refusal:
        said = str(refusal)
    assert "hidden" not in said


def test_audit_a_core_leg_that_does_not_reproduce_the_key_gives_no_name_and_no_workflow() -> None:
    payloads, _ = ci.lower([read(ALPHA, NIGHT_1, ci.CORE_REPOSITORY, items=[run_item(ALPHA, 1, f"Nightly {ALPHA}")])])
    assert "check" not in rows(payloads, "job-failures")[0]
    assert not rows(payloads, "job-failure-ran-in")


def test_a_called_workflow_of_a_hidden_repository_is_left_out_without_the_name() -> None:
    payloads, manifest = ci.lower([failing(ALPHA, 1, called=f"{HIDDEN}/.github/workflows/x.yml@v1")])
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


def test_a_security_item_is_counted_and_not_lowered_beside_the_alerts_it_groups() -> None:
    issue = run_item(ALPHA, 1)
    issue["body"] = issue["body"].replace("kind=run", "kind=security")
    payloads, manifest = ci.lower([read(ALPHA, items=[issue])])
    assert not findings(payloads)
    assert manifest["left_out"] == {"item of kind security": 1}


def test_the_newest_issue_of_one_key_wins_as_it_does_at_the_producer() -> None:
    items = [run_item(ALPHA, 9), closed(run_item(ALPHA, 10))]
    _, manifest = ci.lower([read(ALPHA, items=items)])
    assert last(manifest) == ["CLOSED_AT"]
    assert manifest["left_out"] == {"older issue of one item": 1}


def test_a_second_issue_of_one_key_on_a_later_night_is_a_second_record_of_one_finding() -> None:
    payloads, manifest = ci.lower([failing(ALPHA, 1), failing(ALPHA, 9, NIGHT_2)])
    assert last(manifest) == ["OPEN_AT"]
    assert len(rows(payloads, "ci-records")) == 2
    assert len(rows(payloads, "job-failure-found-in")) == 1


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
    payloads, _ = ci.lower(full_reads())
    for payload in payloads:
        name = payload["entity_type"]
        if name in ci.EDGE_TYPES:
            assert len(normalize_relationship_rows(payload["batch"])) == len(payload["batch"])
        else:
            assert all(set(row) <= properties[ci.NODE_TYPES[name][0]] for row in payload["batch"])


def test_the_longest_names_github_allows_fit_the_row_contract() -> None:
    long = "o" * 39 + "/" + "r" * 100
    document = failing(long, 1)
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
def test_a_job_name_that_names_a_hidden_repository_of_an_unknown_owner_is_refused(job: str) -> None:
    document = read(ALPHA, items=[run_item(ALPHA, 1, job)])
    with pytest.raises(ci.LoweringError, match="not proven public") as refusal:
        ci.lower([document])
    assert "hidden" not in str(refusal.value)
    link = read(ALPHA, items=[run_item(ALPHA, 1, "see https://example.invalid/other-org/hidden-client")])
    with pytest.raises(ci.LoweringError, match="not proven public"):
        ci.lower([link])
    proven = document | {"visibility": [*document["visibility"], visible("other-org/hidden-client")]}
    assert [row["check"] for row in rows(ci.lower([proven])[0], "job-failures")] == [job]
