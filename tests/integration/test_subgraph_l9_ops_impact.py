"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, subgraph, l9-ops, impact, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Does the bounded ``subgraph`` action answer impact questions correctly on ``l9-ops`` data: which repositories
a change to this one reaches, over which edges and with which evidence? Invented packets
(``tests/fixtures/l9_facts/impact/loads.yaml``) pass through the real lowering and the engine's own ``sync``. The
expected answers are written by hand (``expected.yaml``); ``_walk`` reads the same statements a second time without
the lowering tool or the engine. ``tests/integration/test_subgraph_read.py`` proves the action itself on another domain.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.integration.test_l9_ops_topology_sync import OTHER, TENANT, _materialize, driver  # noqa: F401
from tests.unit.test_lower_topology_packets import HIGH, make_bundle, write_index
from tools import lower_topology_packets as lowering

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/l9_facts/impact"
LOADS = yaml.safe_load((FIXTURE / "loads.yaml").read_text(encoding="utf-8"))
EXPECTED = yaml.safe_load((FIXTURE / "expected.yaml").read_text(encoding="utf-8"))
CORE, LIB, APP, VIEWER = (f"repo:example-impact/{name}" for name in ("core", "lib", "app", "viewer"))
HUB, NORTH, EAST, WEST, ZULU = (f"repo:example-impact/{name}" for name in ("hub", "north", "east", "west", "zulu"))
WHOLE = {"nodes": False, "edges": False, "frontier": False}
Fact = tuple[str, str, str]  # from, to, evidence_ref


def _payloads(root: Path, load: str) -> list[dict[str, Any]]:
    """The packets of one load, built as real bundles and lowered as a real load is."""
    directory = root / load
    directory.mkdir()
    entries = []
    for packet in LOADS["loads"][load]:
        repository = packet["repository"]
        claims = [
            {
                "claim_id": stated["claim"],
                "predicate": stated["predicate"],
                "object": stated["object"],
                "subject_id": repository,
                "evidence_refs": [stated["evidence"]],
                "confidence": HIGH,
            }
            for stated in packet["states"]
        ]
        entries.append(
            make_bundle(
                directory,
                repository.removeprefix("repo:"),
                {repository: "git:" + "a" * 40},
                [],
                claims=claims,
                publication=LOADS["runs"][packet["run"]],
                packet_overrides={"packet_id": packet["packet"]},
            )
        )
    return lowering.lower(lowering.read_index(write_index(directory, entries), directory))[0]


def _facts(*loads: str) -> set[Fact]:
    """Every dependency the fixture states, read from the file alone."""
    return {
        (packet["repository"], stated["to"], f"topology:{packet['packet']}/{stated['claim']}")
        for load in loads
        for packet in LOADS["loads"][load]
        for stated in packet["states"]
        if "to" in stated
    }


def _walk(facts: set[Fact], subject: str, direction: str, hops: int) -> tuple[dict[str, int], dict[Fact, int]]:
    """Breadth-first over the stated facts: the hop of each repository reached and of each fact used."""
    distance, used = {subject: 0}, {}
    for hop in range(1, hops + 1):
        for fact in facts:
            ends = {"out": [fact[:2]], "in": [fact[1::-1]], "both": [fact[:2], fact[1::-1]]}[direction]
            for near, far in ends:
                if distance.get(near) == hop - 1:
                    used.setdefault(fact, hop)
                    distance.setdefault(far, hop)
    del distance[subject]
    return distance, used


async def _impact(subject_id: str, **request: Any) -> dict[str, Any]:
    from engine.handlers import handle_subgraph

    asked = {"subject_label": "Repository", "subject_id": subject_id, "edge_types": ["DEPENDS_ON"], "direction": "in"}
    return await handle_subgraph(TENANT, {**asked, **request})


def _nodes(answer: dict[str, Any]) -> list[list[Any]]:
    return [[node["id"], node["hop"]] for node in answer["nodes"]]


def _edges(answer: dict[str, Any]) -> list[list[Any]]:
    return [[e["from"]["id"], e["to"]["id"], e["hop"], e["evidence_ref"]] for e in answer["edges"]]


def _assert_expected(answer: dict[str, Any], name: str) -> None:
    assert _nodes(answer) == EXPECTED[name]["nodes"]
    assert _edges(answer) == EXPECTED[name]["edges"]
    assert answer["truncated"] == WHOLE


@pytest.fixture
def subgraph_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "subgraph_read_enabled", True)


# ── Which repositories, over which edges, with which evidence ──────────────────


@pytest.mark.usefixtures("subgraph_on")
async def test_a_change_reaches_exactly_the_repositories_that_depend_on_it(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    await _materialize(_payloads(tmp_path, "first"))
    answer = await _impact(CORE, max_hops=2)
    _assert_expected(answer, "after_first_load")
    assert answer["subject"] == {"label": "Repository", "id": CORE, "found": True}
    # viewer checks core out and nothing shows that it uses it; other has a dependency of its own, elsewhere.
    assert not {VIEWER, "repo:example-impact/other"} & {node["id"] for node in answer["nodes"]}
    _assert_expected(await _impact(APP, direction="out", max_hops=2), "what_app_rests_on")


@pytest.mark.parametrize(
    ("name", "loads"),
    [
        ("after_first_load", ["first"]),
        ("what_app_rests_on", ["first"]),
        ("after_second_load", ["first", "second"]),
    ],
)
def test_a_second_reading_of_the_fixture_agrees_with_the_hand_written_answer(name: str, loads: list[str]) -> None:
    request = EXPECTED[name]["request"]
    distance, used = _walk(_facts(*loads), request["subject_id"], request["direction"], request["max_hops"])
    assert distance == dict(EXPECTED[name]["nodes"])
    assert used == {(source, target, ref): hop for source, target, hop, ref in EXPECTED[name]["edges"]}


@pytest.mark.usefixtures("subgraph_on")
async def test_the_places_that_name_a_repository_are_read_with_their_kind(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    """Which file and line names it, and whether that is a use or only a checkout."""
    await _materialize(_payloads(tmp_path, "first"))
    answer = await _impact(CORE, edge_types=["REFERS_TO", "DECLARED_IN"], direction="both", max_hops=2)
    named = {
        (p["declaring_repository_id"], p["reference_kind"], p["source_path"], p["source_line"])
        for p in (node["properties"] for node in answer["nodes"] if node["label"] == "RepositoryReference")
    }
    assert named == {
        (LIB, "package", "pyproject.toml", 19),
        (VIEWER, "checkout_only", ".github/workflows/ci.yml", 30),
    }
    assert [n for n in _nodes(answer) if n[0].startswith("repo:")] == [[LIB, 2], [VIEWER, 2]]
    assert all(edge["evidence_ref"] for edge in answer["edges"])


# ── Bounds: a cut answer says that it is cut ───────────────────────────────────


@pytest.mark.usefixtures("subgraph_on")
async def test_each_bound_cuts_and_is_reported(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    for load in ("first", "second"):
        await _materialize(_payloads(tmp_path, load))

    # Hops. `truncated` does not speak of them: a repository at the last hop is the sign that more may follow.
    # With MATCH_FACT_STATUS_ENABLED `hop_bound_cut` says it (test_subgraph_fact_status.py); it is off here.
    near = await _impact(CORE, max_hops=1)
    assert _nodes(near) == [[LIB, 1]]
    assert near["truncated"] == WHOLE
    assert near["nodes"][-1]["hop"] == near["limits"]["max_hops"] == 1

    # Nodes: three repositories depend on hub, two fit.
    nodes = await _impact(HUB, max_hops=1, limit=2)
    assert _nodes(nodes) == [[EAST, 1], [NORTH, 1]]
    assert nodes["truncated"] == {**WHOLE, "nodes": True}

    # Edges: lib is one dependent with two pieces of evidence, one fits.
    edges = await _impact(CORE, max_hops=1, limit=1)
    assert _edges(edges) == EXPECTED["after_second_load"]["edges"][:1]
    assert edges["truncated"] == {**WHOLE, "edges": True}

    # Frontier: the way back from the three dependents to hub fills the second query, so zulu is not read.
    frontier = await _impact(HUB, direction="both", max_hops=2, limit=4)
    assert _nodes(frontier) == [[EAST, 1], [NORTH, 1], [WEST, 1]]
    assert frontier["truncated"] == {**WHOLE, "frontier": True}
    whole = await _impact(HUB, direction="both", max_hops=2, limit=5)
    assert _nodes(whole) == [[EAST, 1], [NORTH, 1], [WEST, 1], [ZULU, 2]]
    assert whole["truncated"] == WHOLE


@pytest.mark.usefixtures("subgraph_on")
async def test_no_answer_is_cut_in_silence(driver: Any, tmp_path: Path) -> None:  # noqa: F811
    """Four subjects, every direction and hop bound, limits up to the whole answer, against the reading of the fixture."""
    for load in ("first", "second"):
        await _materialize(_payloads(tmp_path, load))
    facts = _facts("first", "second")
    cut = 0
    for subject in (CORE, APP, HUB, ZULU):
        for direction in ("in", "out", "both"):
            for hops in (1, 2, 3):
                distance, used = _walk(facts, subject, direction, hops)
                beyond = _walk(facts, subject, direction, hops + 1)[0].keys() - distance.keys()
                for limit in range(1, 7):
                    asked = f"{subject} {direction} hops={hops} limit={limit}"
                    answer = await _impact(subject, direction=direction, max_hops=hops, limit=limit)
                    nodes = dict(_nodes(answer))
                    edges = {(source, target, ref): hop for source, target, hop, ref in _edges(answer)}
                    assert nodes.items() <= distance.items(), asked  # what is returned is true
                    assert edges.items() <= used.items(), asked
                    if any(answer["truncated"].values()):
                        cut += 1
                        continue
                    assert (nodes, edges) == (distance, used), asked
                    assert not beyond or hops in nodes.values(), asked  # the sign that the hop bound may have cut
    assert cut > 0


# ── Ended facts ────────────────────────────────────────────────────────────────


def _withdrawal(from_id: str, to_id: str, evidence_ref: str) -> dict[str, Any]:
    row = {"relationship_type": "DEPENDS_ON", "evidence_ref": evidence_ref, "from_id": from_id, "to_id": to_id}
    row |= {"evidence_version": 1, "op": "withdraw", "reason": "source_invalidated"}
    return {"entity_type": "depends-on", "batch": [row]}


@pytest.mark.usefixtures("subgraph_on")
async def test_a_withdrawn_dependency_is_not_shown_and_nothing_is_reached_through_it(
    driver: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "relationship_withdrawal_enabled", True)
    for load in ("first", "second"):
        await _materialize(_payloads(tmp_path, load))
    old, new, onward = EXPECTED["after_second_load"]["edges"]

    # One of two pieces of evidence is withdrawn: the dependency is live on the other.
    await _materialize([_withdrawal(LIB, CORE, old[3])])
    answer = await _impact(CORE, max_hops=2)
    assert _nodes(answer) == [[LIB, 1], [APP, 2]]
    assert _edges(answer) == [new, onward]
    assert answer["withdrawn_skipped"] == 1

    # Both are withdrawn: lib is no dependent of core, and app was one only through lib.
    await _materialize([_withdrawal(LIB, CORE, new[3])])
    answer = await _impact(CORE, max_hops=2)
    assert (answer["nodes"], answer["edges"], answer["withdrawn_skipped"]) == ([], [], 2)
    assert answer["truncated"] == WHOLE
    assert _edges(await _impact(LIB, max_hops=1)) == [[APP, LIB, 1, onward[3]]]  # app's own dependency is untouched


@pytest.mark.usefixtures("subgraph_on")
async def test_a_dependency_the_newest_packet_does_not_state_can_be_told_from_one_it_states(
    driver: Any,  # noqa: F811
    tmp_path: Path,
) -> None:
    """With MATCH_FACT_STATUS_ENABLED off, as here, the action gives no status. With it on, a dependency says "not
    known", because the pack declares no fact for it. Asked inwards, the answer holds what a reader needs to find it.

    ``app``'s newest packet does not state the dependency on ``lib``. Nothing shows that it ended, so the edge is
    returned; it is unconfirmed, and a reader who takes every edge for a confirmed one is wrong.
    """
    for load in ("first", "second"):
        await _materialize(_payloads(tmp_path, load))
    answer = await _impact(CORE, max_hops=2)
    _assert_expected(answer, "after_second_load")
    newest = {node["id"]: node["properties"]["packet_id"] for node in answer["nodes"]}
    assert newest == {LIB: "packet:lib-2", APP: "packet:app-2"}
    confirmed = {
        (source, target)
        for source, target, _, ref in _edges(answer)
        if ref.startswith(f"topology:{newest[source]}/")
    }  # fmt: skip
    assert confirmed == {(LIB, CORE)}


# ── Tenants, flag and grant ────────────────────────────────────────────────────

BUYER = "supply_opportunity_to_buyer_facility"
VOLATILE = {"query_id", "execution_time_ms"}
FACILITIES = [
    {
        "facility_id": f"res.partner:{number}",
        "name": f"Synthetic site {number}",
        "contamination_tolerance": tolerance,
        "direction": "in",
        "form": "PELLET",
        "processed_polymers": [{"code": "PET", "line_id": f"line-{number}"}],
    }
    for number, tolerance in ((9001, 0.10), (9002, 0.05))
]


async def _plasticos() -> tuple[Any, Any]:
    """The PlasticOS answers to one sync and one match, without the fields that change with every call."""
    from engine.handlers import handle_match, handle_sync

    synced = await handle_sync(OTHER, {"entity_type": "facilities", "batch": FACILITIES})
    assert synced["status"] == "success"
    query = {"polymer_type": "PET", "contamination_pct": 0.04}
    matched = await handle_match(OTHER, {"query": query, "match_direction": BUYER, "top_n": 10})
    assert len(matched["candidates"]) == len(FACILITIES)
    return tuple({k: v for k, v in answer.items() if k not in VOLATILE} for answer in (synced, matched))


async def test_two_tenants_do_not_meet_and_the_flag_moves_no_plasticos_answer(
    driver: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_subgraph

    await _materialize(_payloads(tmp_path, "first"))
    await _plasticos()  # the first sync creates; the two compared below both update
    monkeypatch.setattr(settings, "subgraph_read_enabled", False)
    off = await _plasticos()
    monkeypatch.setattr(settings, "subgraph_read_enabled", True)
    assert await _plasticos() == off

    _assert_expected(await _impact(CORE, max_hops=2), "after_first_load")
    ontology = yaml.safe_load((settings.domains_root / OTHER / "spec.yaml").read_text(encoding="utf-8"))["ontology"]
    request = {"subject_label": "Facility", "subject_id": "res.partner:9001", "direction": "both", "max_hops": 3}
    other = await handle_subgraph(OTHER, {**request, "edge_types": sorted({e["type"] for e in ontology["edges"]})[:16]})
    assert other["subject"]["found"]
    assert other["edges"]
    declared = {node["label"] for node in ontology["nodes"]}
    assert {node["label"] for node in other["nodes"]} <= declared
    assert "Repository" not in declared
    assert "example-impact" not in str(other)


async def test_without_the_flag_or_without_the_grant_the_action_is_refused(
    driver: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from chassis.errors import FeatureNotEnabled
    from engine.config.settings import settings
    from engine.handlers import ValidationError

    await _materialize(_payloads(tmp_path, "first"))
    assert settings.subgraph_read_enabled is False  # the default, not set here
    with pytest.raises(FeatureNotEnabled):
        await _impact(CORE, max_hops=2)
    monkeypatch.setattr(settings, "subgraph_read_enabled", True)
    monkeypatch.setattr(settings, "l9_env", "staging")
    with pytest.raises(ValidationError, match="lacks capability 'subgraph:read'"):
        await _impact(CORE, max_hops=2)
