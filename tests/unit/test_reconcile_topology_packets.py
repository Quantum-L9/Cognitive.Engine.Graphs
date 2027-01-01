"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-ops, topology-packet, currentness, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

``tools/lower_topology_packets.py --reconcile``: when a fact the newest packet does not state is retired, and when
it stays unconfirmed. The rule is Topology's (ADR-0041 gate 1 and ADR-0078); the cases of its own reconciliation
tests are repeated here per extractor family. Bundles are synthetic 1.4.0 packets.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from engine.sync.generator import admit_versioned_relationship_rows
from tests.unit.test_lower_topology_packets import (
    ACTION,
    ALPHA,
    BETA,
    CAP_CMD,
    CAP_ROUTE,
    HIGH,
    REV_A,
    REV_B,
    _claim,
    _edge,
    _rows,
    make_bundle,
    write_index,
)
from tools import lower_topology_packets as lowering

pytestmark = pytest.mark.unit

V1, V2 = "l9.interpretation-coverage/v1", "l9.interpretation-coverage/v2"
SECRETS = "l9.secret-path-policy/v1@1.0.0"
FAMILY = {"command": "manifest", "http-route": "route", "library-export": "manifest"}


def published(day: int) -> dict[str, Any]:
    return {"run_id": 7000 + day, "published_at": f"2026-12-{day:02d}T00:00:00Z"}


def family(name: str, status: str = "complete", *, excluded: int | None = 0, extractor: str = "v1") -> dict[str, Any]:
    out: dict[str, Any] = {"family_id": name, "extractor_ids": [f"{name}/{extractor}"], "scope_status": status}
    return out | ({} if excluded is None else {"files_excluded": {"secret_path": excluded}})


def coverage(repository: str, *families: dict[str, Any], policy: str = V2, **extra: Any) -> dict[str, Any]:
    """One coverage record of ``repository``, complete in every family by default."""
    record = {
        "scope_id": repository,
        "source_packet_id": f"packet:model-of-{repository}",
        "coverage_policy": policy,
        "coverage": "complete",
        "exclusion_policy": SECRETS if policy == V2 else None,
        "tracked_tree_oid": "e" * 40,
        "families": list(families) or [family("manifest"), family("route"), family("workflow")],
    }
    return record | extra


def _statement(name: str, extractor: str, subject: str, says: tuple[str, str], at: tuple[str, int]) -> Any:
    predicate, stated = says
    source = {"source_path": at[0], "line_number": at[1], "source_revision": REV_A}
    return {
        "evidence_id": f"evidence:{name}",
        "subject_id": subject,
        "source_ref": source | {"packet_id": f"packet:model-of-{subject}"},
        "value": {"extractor_id": f"{extractor}/v1", "predicate": predicate, "object": stated},
    }


def packet(
    root: Path,
    repository: str,
    provides: list[str],
    day: int,
    *,
    seed: str | None = None,
    record: dict[str, Any] | None = None,
    version: str = "1.4.0",
    refers_to_beta_at: tuple[int, ...] = (),
    evidence: Callable[[list[dict[str, Any]]], None] | None = None,
    edges: Callable[[list[dict[str, Any]]], None] | None = None,
) -> dict[str, Any]:
    """One packet of ``repository`` stating exactly these capabilities, each on its own evidence and family."""
    root.mkdir(parents=True, exist_ok=True)
    facts, stated = [], []
    for capability in provides:
        kind, number = capability.split(":")[1], int(capability[-1], 16)
        name = f"{kind}-{number}"
        says = (f"states.{kind}", capability)
        stated.append(_statement(name, FAMILY[kind], repository, says, ("src/app.py", number)))
        facts.append(_edge(number, "EXPOSES", repository, capability, [f"evidence:{name}"]))
    claims = []
    if refers_to_beta_at:
        lines = [f"line-{line}" for line in refers_to_beta_at]
        uses = ACTION.format("x")
        stated += [
            _statement(name, "workflow", repository, ("workflow.uses_action", uses), (".github/workflows/ci.yml", line))
            for name, line in zip(lines, refers_to_beta_at, strict=True)
        ]
        refs = [f"evidence:{name}" for name in lines]
        claims = [_claim(1, "workflow.uses_action", uses, repository, evidence_refs=refs)]
    stated = stated or [_statement("none", "manifest", repository, ("states.nothing", "x"), ("README.md", 1))]
    if evidence is not None:
        evidence(stated)
    if edges is not None:
        edges(facts)
    return make_bundle(
        root,
        repository.removeprefix("repo:"),
        {repository: REV_A},
        facts,
        seed=seed or str(day),
        publication=published(day),
        compact=True,
        claims=claims or None,
        evidence=stated,
        coverage=[record or coverage(repository)] if version == "1.4.0" else None,
        packet_overrides={"packet_version": version},
    )


def run(
    root: Path, entries: list[dict[str, Any]], previous: lowering.Reconciliation | None = None, *, complete: bool = True
) -> lowering.Reconciliation:
    bundles = lowering.read_index(write_index(root, entries), root)
    if previous is None:
        return lowering.reconcile(bundles)[0]
    return lowering.reconcile(bundles, previous.accepted, [] if complete else previous.withdrawals)[0]


def outcomes(result: lowering.Reconciliation) -> dict[tuple[str, str, str], tuple[str, str | None]]:
    return {
        (o["relationship_type"], o["from_id"], o["to_id"]): (o["outcome"], o.get("because")) for o in result.outcomes
    }


ROUTE_FACT = ("PROVIDES", ALPHA, CAP_ROUTE)


def _omitted(tmp_path: Path, first: dict[str, Any], second: dict[str, Any]) -> lowering.Reconciliation:
    """``alpha`` states a command and a route, then the command only."""
    before = run(tmp_path / "a", [packet(tmp_path / "a", ALPHA, [CAP_CMD, CAP_ROUTE], 10, **first)])
    return run(tmp_path / "b", [packet(tmp_path / "b", ALPHA, [CAP_CMD], 11, **second)], before)


# ── A qualified absence retires exactly one fact ─────────────────────────────


def test_a_complete_comparable_newer_observation_retires_exactly_the_absent_fact(tmp_path: Path) -> None:
    # Another family of the same packet is partial: completeness is judged per family.
    now = coverage(ALPHA, family("route"), family("manifest"), family("prose", "partial"), coverage="partial")
    result = _omitted(tmp_path, {}, {"record": now})
    assert outcomes(result) == {
        ("PROVIDES", ALPHA, CAP_CMD): ("superseded", None),
        ROUTE_FACT: ("retired", None),
    }
    (retired,) = [o for o in result.outcomes if o["outcome"] == "retired"]
    observation = retired["observation"]
    assert (observation["run_id"], observation["published_at"]) == ("7011", "2026-12-11T00:00:00Z")
    assert observation["packet_id"] == _rows(result.batches, "repositories")[-1]["packet_id"]
    assert retired["families"][0]["family_id"] == "route"
    (withdrawal,) = [r for r in _rows(result.withdrawals, "provides") if r["to_id"] == CAP_ROUTE]
    assert withdrawal["evidence_version"] == observation["evidence_version"] == 1796947200
    assert {r["to_id"] for r in result.accepted[1:]} == {CAP_CMD}
    for payload in result.withdrawals + result.batches:
        if kind := lowering.EDGE_TYPES.get(payload["entity_type"]):
            assert admit_versioned_relationship_rows(payload["batch"], kind)[1] == []


# ── Anything less leaves it unconfirmed ──────────────────────────────────────

FULL = [family("manifest"), family("workflow")]


def unbound(**extra: Any) -> dict[str, Any]:
    """Complete in every family, over no source tree: Topology leaves the key out rather than writing null."""
    return {key: value for key, value in coverage(ALPHA, **extra).items() if key != "tracked_tree_oid"}


@pytest.mark.parametrize(
    ("first", "second", "because"),
    [
        pytest.param({}, {"version": "1.3.0"}, "carries no coverage", id="newest-1.3.0"),
        pytest.param({"version": "1.3.0"}, {}, "stated it carries no coverage", id="stated-by-1.3.0"),
        pytest.param({}, {"record": coverage(ALPHA, family("route", "partial"), *FULL)}, "partial", id="partial"),
        pytest.param(
            {}, {"record": coverage(ALPHA, family("route", "not_consulted"), *FULL)}, "not_consulted", id="not-consulted"
        ),
        pytest.param({}, {"record": coverage(ALPHA, *FULL)}, "not in the newest packet's family", id="unknown-family"),
        pytest.param(
            {}, {"record": coverage(ALPHA, family("route", extractor="v2"), *FULL)}, "extractor", id="other-extractor"
        ),
        pytest.param(
            {},
            {"record": coverage(ALPHA, family("route", excluded=None), family("manifest", excluded=None), policy=V1)},
            "another policy",
            id="other-coverage-policy",
        ),
        pytest.param(
            {}, {"record": coverage(ALPHA, exclusion_policy="l9.secret-path-policy/v2@2.0.0")}, "another policy", id="other-exclusion-policy"
        ),
        pytest.param({}, {"record": coverage(ALPHA, family("route", excluded=1), *FULL)}, "more files", id="grown-exclusions"),
        pytest.param({}, {"record": coverage(ALPHA, tracked_tree_oid=None)}, "no source tree", id="unbound-tree"),
        pytest.param({}, {"record": unbound()}, "newest packet's coverage is bound to no source tree", id="no-tree-key"),
        pytest.param({"record": unbound()}, {}, "stated it is bound to no source tree", id="stated-over-no-tree"),
        pytest.param(
            {"record": coverage(ALPHA, family("route"), family("other") | {"extractor_ids": ["route/v1"]}, *FULL)},
            {},
            "exactly one extractor family",
            id="two-families",
        ),
    ],
)  # fmt: skip
def test_an_unqualified_absence_retires_nothing(
    first: dict[str, Any], second: dict[str, Any], because: str, tmp_path: Path
) -> None:
    result = _omitted(tmp_path, first, second)
    outcome, reason = outcomes(result)[ROUTE_FACT]
    assert outcome == "unconfirmed"
    assert because in str(reason)
    assert CAP_ROUTE not in {r["to_id"] for r in _rows(result.withdrawals, "provides")}
    assert CAP_ROUTE in {r["to_id"] for r in result.accepted[1:]}  # carried, with what it was last seen under


@pytest.mark.parametrize("damage", ["value", "source_ref", "subject_id"])
def test_a_broken_evidence_chain_retires_nothing(damage: str, tmp_path: Path) -> None:
    def broken(records: list[dict[str, Any]]) -> None:
        for record in records:
            if damage == "source_ref":
                record["source_ref"].pop("packet_id")
            else:
                record.pop(damage)

    outcome, reason = outcomes(_omitted(tmp_path, {"evidence": broken}, {}))[ROUTE_FACT]
    assert (outcome, reason) == ("unconfirmed", "its evidence names no extractor of the covered source")


def test_no_growth_is_measured_from_when_the_fact_was_last_present(tmp_path: Path) -> None:
    two = coverage(ALPHA, family("route", excluded=2), *FULL)
    assert outcomes(_omitted(tmp_path / "same", {"record": two}, {"record": two}))[ROUTE_FACT][0] == "retired"
    assert outcomes(_omitted(tmp_path / "fewer", {"record": two}, {}))[ROUTE_FACT][0] == "retired"


def test_a_v1_family_that_is_complete_is_comparable_with_itself(tmp_path: Path) -> None:
    v1 = coverage(ALPHA, *(family(n, excluded=None) for n in ("route", "manifest")), policy=V1)
    assert outcomes(_omitted(tmp_path, {"record": v1}, {"record": v1}))[ROUTE_FACT][0] == "retired"


def test_what_the_packet_still_states_but_the_tool_refuses_is_no_absence(tmp_path: Path) -> None:
    def conflicting(edges: list[dict[str, Any]]) -> None:
        edges[-1]["confidence"] = {**HIGH, "conflict_status": "confirmed"}

    before = run(tmp_path / "a", [packet(tmp_path / "a", ALPHA, [CAP_CMD, CAP_ROUTE], 10)])
    refused = [packet(tmp_path / "b", ALPHA, [CAP_CMD, CAP_ROUTE], 11, edges=conflicting)]
    # Topology projects no edge at all from a conflicting claim: only the evidence still states the route.
    unprojected = [packet(tmp_path / "c", ALPHA, [CAP_CMD, CAP_ROUTE], 11, edges=lambda edges: edges.pop())]
    for root, entries in (("b", refused), ("c", unprojected)):
        outcome, reason = outcomes(run(tmp_path / root, entries, before))[ROUTE_FACT]
        assert outcome == "unconfirmed"
        assert "still states it" in str(reason)


@pytest.mark.parametrize("projected", [True, False], ids=["refused-edge", "evidence-only"])
@pytest.mark.parametrize("change", [{"excluded": 0}, {"policy": "l9.secret-path-policy/v2@2.0.0"}], ids=str)
def test_a_fact_last_stated_in_a_refused_form_is_not_retired_by_its_older_coverage(
    change: dict[str, Any], projected: bool, tmp_path: Path
) -> None:
    """Stated, stated but refused under another coverage, absent under the first: more was excluded, or otherwise."""

    def refuse(edges: list[dict[str, Any]]) -> None:
        edges[-1]["confidence"] = {**HIGH, "conflict_status": "confirmed"}
        if not projected:
            edges.pop()

    two = coverage(ALPHA, family("route", excluded=2), *FULL)
    other = coverage(ALPHA, family("route", excluded=change.get("excluded", 2)), *FULL)
    other["exclusion_policy"] = change.get("policy", SECRETS)

    def then(day: int, provides: list[str], before: Any, **options: Any) -> lowering.Reconciliation:
        root = tmp_path / str(day)
        return run(root, [packet(root, ALPHA, provides, day, **{"record": two} | options)], before)

    both = [CAP_CMD, CAP_ROUTE]
    first = then(10, both, None)
    kept = json.dumps(first.accepted)
    refused = then(11, both, first, record=other, edges=refuse)
    assert json.dumps(first.accepted) == kept  # the previous run's record is read, never written
    third = then(12, [CAP_CMD], refused)
    assert outcomes(third)[ROUTE_FACT] == ("unconfirmed", "it was last stated in a form that is not lowered")
    assert outcomes(then(14, [CAP_CMD], then(13, both, third)))[ROUTE_FACT] == ("retired", None)


def test_a_repository_that_a_run_does_not_carry_is_carried_whole(tmp_path: Path) -> None:
    before = run(
        tmp_path / "a", [packet(tmp_path / "a", ALPHA, [CAP_CMD], 10), packet(tmp_path / "a", BETA, [CAP_CMD], 10)]
    )
    after = run(tmp_path / "b", [packet(tmp_path / "b", ALPHA, [], 11)], before)
    assert outcomes(after) == {("PROVIDES", ALPHA, CAP_CMD): ("retired", None)}
    assert [r["from_id"] for r in after.accepted[1:]] == [BETA]
    assert after.accepted[0]["observations"].keys() == {ALPHA, BETA}


# ── Over several runs ────────────────────────────────────────────────────────


def test_an_absence_first_seen_in_a_partial_run_is_retired_by_a_later_complete_one(tmp_path: Path) -> None:
    partial = {"record": coverage(ALPHA, family("route", "partial"), *FULL)}
    second = _omitted(tmp_path, {}, partial)
    assert outcomes(second)[ROUTE_FACT][0] == "unconfirmed"
    third = run(tmp_path / "c", [packet(tmp_path / "c", ALPHA, [CAP_CMD], 12)], second)
    assert outcomes(third)[ROUTE_FACT] == ("retired", None)
    fourth = run(tmp_path / "d", [packet(tmp_path / "d", ALPHA, [CAP_CMD], 13)], third)
    assert ROUTE_FACT not in outcomes(fourth)  # settled once


def test_an_earlier_run_without_coverage_is_superseded_but_never_retired(tmp_path: Path) -> None:
    root = tmp_path / "a"
    plain = lowering.lower(
        lowering.read_index(write_index(root, [packet(root, ALPHA, [CAP_CMD, CAP_ROUTE], 10, refers_to_beta_at=(3,)), packet(root, BETA, [], 10)]), root)
    )[0]  # fmt: skip
    after, _ = lowering.reconcile(
        lowering.read_index(
            write_index(tmp_path / "b", [packet(tmp_path / "b", ALPHA, [CAP_CMD], 11), packet(tmp_path / "b", BETA, [], 11)]), tmp_path / "b"
        ),
        lowering.accepted_from_batches(plain),
    )  # fmt: skip
    found = outcomes(after)
    command = found.pop(("PROVIDES", ALPHA, CAP_CMD))
    assert command == ("superseded", None)
    assert {o for o, _ in found.values()} == {"unconfirmed"}
    assert len(found) == 4  # the route, and the dependency with the two edges of its reference


def test_a_publication_older_than_the_previous_run_is_refused(tmp_path: Path) -> None:
    after = run(tmp_path / "a", [packet(tmp_path / "a", ALPHA, [CAP_CMD], 11)])
    for day, seed in ((10, "x"), (11, "other")):
        root = tmp_path / seed
        older = [packet(root, ALPHA, [CAP_CMD], day, seed=seed)]
        with pytest.raises(lowering.LoweringError, match="not newer than the previous one"):
            run(root, older, after)
    same = tmp_path / "same"  # the same packet of the same publication: nothing to settle
    assert run(same, [packet(same, ALPHA, [CAP_CMD], 11)], after).outcomes == []


def test_a_line_that_ends_retires_its_reference_and_leaves_the_others(tmp_path: Path) -> None:
    def load(day: int, *lines: int) -> list[dict[str, Any]]:
        root = tmp_path / str(day)
        return [packet(root, ALPHA, [], day, refers_to_beta_at=lines), packet(root, BETA, [], day)]

    before = run(tmp_path / "10", load(10, 12, 30))
    after = run(tmp_path / "11", load(11, 14), before)
    ended = {f: o for f, (o, _) in outcomes(after).items() if o == "retired"}
    first, second = (
        r["reference_id"] for r in sorted(_rows(before.batches, "references"), key=lambda r: r["source_line"])
    )
    assert ended == {("DECLARED_IN", second, ALPHA): "retired", ("REFERS_TO", second, BETA): "retired"}
    assert [r["reference_id"] for r in _rows(after.batches, "references")] == [first]
    assert [p["entity_type"] for p in after.withdrawals] == ["reference-declared-in", "reference-to", "depends-on"]


# ── Order, replay and the files of a run ─────────────────────────────────────


def test_a_repository_becomes_current_only_after_its_new_evidence(tmp_path: Path) -> None:
    root = tmp_path / "a"
    result = run(root, [packet(root, ALPHA, [CAP_CMD], 10, refers_to_beta_at=(3,)), packet(root, BETA, [], 10)])
    kinds = [p["entity_type"] for p in result.batches]
    assert kinds == ["repositories", "capabilities", "references", *lowering.EDGE_TYPES, "repositories"]
    version = lowering._seconds(published(10)["published_at"])
    first = [{"repository_id": r, "sync_version": version} for r in (ALPHA, BETA)]
    assert result.batches[0]["batch"] == first  # an endpoint for new edges; it names no packet
    assert all(r["packet_id"] for r in result.batches[-1]["batch"])
    versions = {r["evidence_version"] for p in result.batches for r in p["batch"] if "evidence_ref" in r}
    assert (
        versions == {version} == {r["sync_version"] for p in result.batches for r in p["batch"] if "sync_version" in r}
    )


def test_withdrawals_of_a_run_that_may_have_stopped_are_sent_again(tmp_path: Path) -> None:
    second = _omitted(tmp_path, {}, {})
    assert len(_rows(second.withdrawals, "provides")) == 2
    root = tmp_path / "c"
    entries = [packet(root, ALPHA, [CAP_CMD], 12)]
    again = run(root, entries, second, complete=False)
    assert again.withdrawals[: len(second.withdrawals)] == second.withdrawals
    assert run(root, entries, second).withdrawals == again.withdrawals[len(second.withdrawals) :]
    # A return to the first packet states that evidence again: its old withdrawals are not sent.
    root = tmp_path / "d"
    back = run(root, [packet(root, ALPHA, [CAP_CMD, CAP_ROUTE], 12, seed="10")], second, complete=False)
    assert {r["evidence_ref"] for r in _rows(back.withdrawals, "provides")} == {
        r["evidence_ref"] for r in _rows(second.batches, "provides")
    }


def _main(root: Path, index: Path, *more: str) -> int:
    return lowering.main(["--root", str(root.parent), "--index", str(index), "--bundle-root", str(root), *more])


def test_the_command_writes_a_deterministic_run_and_reads_it_back(tmp_path: Path, capsys: Any) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    first = write_index(a, [packet(a, ALPHA, [CAP_CMD, CAP_ROUTE], 10)]) if a.mkdir() is None else a
    second = write_index(b, [packet(b, ALPHA, [CAP_CMD], 11)]) if b.mkdir() is None else b
    assert _main(a, first, "--reconcile", "--out", str(a / "out")) == 0
    for name in ("one", "two"):
        out = str(b / name)
        assert _main(b, second, "--reconcile", "--previous", str(a / "out"), "--previous-complete", "--out", out) == 0
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert summary["outcomes"] == {"superseded": 1, "retired": 1, "unconfirmed": 0}
    files = {name: {p.name: p.read_bytes() for p in (b / name).iterdir()} for name in ("one", "two")}
    assert files["one"] == files["two"]
    assert set(files["one"]) == {
        "LOWER-RECEIPT.md",
        "accepted.jsonl",
        "batches.jsonl",
        "manifest.jsonl",
        "reconciliation.jsonl",
        "withdrawals.jsonl",
    }
    head = json.loads(files["one"]["manifest.jsonl"].splitlines()[1])
    assert (head["withdrawals_emitted"], head["retirement"]) == (2, lowering.RECONCILED)
    stated = head["inputs"][0]["scope_coverage"][0]
    assert stated["exclusion_policy"] == SECRETS
    assert stated["files_excluded"] == {"manifest": 0, "route": 0, "workflow": 0}


@pytest.mark.parametrize(
    "options", [["--reconcile", "--withdraw-superseded", "--previous", "x"], ["--previous-complete"]]
)
def test_options_that_contradict_are_refused(options: list[str], tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        lowering.main(["--index", "i", "--bundle-root", "b", "--out", "o", *options])


def test_superseded_reference_edges_are_withdrawn_by_the_older_option_too(tmp_path: Path) -> None:
    """``--withdraw-superseded`` looked a reference's repository up by the reference id and stopped with KeyError."""

    def plain(day: int) -> list[dict[str, Any]]:
        root = tmp_path / str(day)
        entries = [packet(root, ALPHA, [], day, refers_to_beta_at=(3,)), packet(root, BETA, [], day)]
        return lowering.lower(lowering.read_index(write_index(root, entries), root))[0]

    old, new = plain(10), plain(11)
    withdrawn = lowering.superseded_withdrawals(old, new)
    assert {p["entity_type"] for p in withdrawn} == {"depends-on", "reference-declared-in", "reference-to"}
    (row,) = _rows(withdrawn, "reference-to")
    assert row["from_id"] == _rows(old, "references")[0]["reference_id"]
    assert REV_B not in json.dumps(withdrawn)


# ── F-938-1: comparable with the reading in which the fact was last present ──


@pytest.mark.parametrize(
    ("ends", "last_present"),
    [
        pytest.param(coverage(ALPHA, family("route", excluded=2), *FULL), coverage(ALPHA), id="exclusions-grew-since"),
        pytest.param(
            coverage(ALPHA), coverage(ALPHA, exclusion_policy="l9.secret-path-policy/v2@2.0.0"), id="policy-changed-since"
        ),
    ],
)  # fmt: skip
def test_a_fact_the_last_packet_stated_but_the_tool_refused_was_present_then(
    ends: dict[str, Any], last_present: dict[str, Any], tmp_path: Path
) -> None:
    """The second packet states the route with a conflict: it is present, under that packet's policy and exclusions.

    ADR-0078 compares the absence with the last presence, not with the last row that was lowered.
    """

    def conflicting(edges: list[dict[str, Any]]) -> None:
        edges[-1]["confidence"] = {**HIGH, "conflict_status": "confirmed"}

    both = [CAP_CMD, CAP_ROUTE]
    one, two, three = (tmp_path / name for name in ("one", "two", "three"))
    first = run(one, [packet(one, ALPHA, both, 10, record=ends)])
    second = run(two, [packet(two, ALPHA, both, 11, record=last_present, edges=conflicting)], first)
    assert "still states it" in str(outcomes(second)[ROUTE_FACT][1])
    third = run(three, [packet(three, ALPHA, [CAP_CMD], 12, record=ends)], second)
    assert outcomes(third)[ROUTE_FACT][0] == "unconfirmed"


def test_every_evidence_of_a_fact_must_be_shown_to_be_gone(tmp_path: Path) -> None:
    """One fact on two edges of two families: a complete reading of one of them ends nothing."""

    def second_source(records: list[dict[str, Any]]) -> None:
        records.append(_statement("again", "workflow", ALPHA, ("serves", CAP_ROUTE), (".github/workflows/ci.yml", 1)))

    def second_edge(edges: list[dict[str, Any]]) -> None:
        edges.append(_edge(99, "EXPOSES", ALPHA, CAP_ROUTE, ["evidence:again"]))

    half = coverage(ALPHA, family("route"), family("manifest"), family("workflow", "partial"))
    result = _omitted(tmp_path, {"evidence": second_source, "edges": second_edge}, {"record": half})
    assert outcomes(result)[ROUTE_FACT] == ("unconfirmed", "the family was read partial")
