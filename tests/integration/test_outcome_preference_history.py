"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, outcomes, scoring, feedback]
owner: engine-team
status: active
--- /L9_META ---

tests/integration/test_outcome_preference_history.py
L8 item 3, producer side, on a real graph: an outcome recorded by
``handle_outcomes`` with ``query_entity_id`` is stored in the shape
``preference_attention`` reads — ``(qe)-[:RESULTED_IN]->(o:DockingResult)``,
``o.outcome_type`` and ``o.community_id`` copied from the candidate — and only
for the named query entity. Nodes are written by ``handle_sync``; raw Cypher
only reads the result back and wipes the database.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.graph.driver import GraphDriver
from engine.handlers import handle_outcomes, handle_sync, init_dependencies
from engine.state import get_state
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT

pytestmark = pytest.mark.integration

TENANT = "it-outcome-preference"
DIRECTION = "window_to_depot"


def _write_pack(root: Path, variant: Callable[[dict[str, Any]], None] | None = None) -> None:
    raw = yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml").read_text())
    raw["domain"]["id"] = TENANT
    nodes = {n["label"]: n for n in raw["ontology"]["nodes"]}
    nodes["OrbitalDepot"]["properties"].append({"name": "community_id", "type": "int"})
    nodes["LaunchWindow"]["managedby"] = "sync"
    raw["sync"]["endpoints"].append(
        {"path": "/v1/sync/launch-windows", "method": "POST", "batchstrategy": "UNWINDMERGE"}
        | {"targetnode": "LaunchWindow", "idproperty": "window_id"}
    )
    raw["scoring"]["dimensions"].append(
        {
            "name": "launch_preference",
            "source": "computed",
            "computation": "preference_attention",
            "candidateprop": "community_id",
            "weightkey": "w_preference",
            "defaultweight": 0.1,
            "metadata": {"success_value": "success", "success_property": "outcome_type"},
        }
    )
    # #567's strict validation: a preference_attention dimension needs a traversal step
    # that binds `qe`, here the queryentity label the producer links outcomes from.
    raw["ontology"]["edges"].append(
        {
            "type": "CONSIDERED",
            "from": "LaunchWindow",
            "to": "OrbitalDepot",
            "direction": "DIRECTED",
            "category": "transaction",
            "managedby": "api",
        }
    )
    raw["traversal"] = {
        "steps": [
            {
                "name": "bind_query_window",
                "pattern": "(qe:LaunchWindow)-[:CONSIDERED]->(candidate:OrbitalDepot)",
                "required": False,
                "matchdirections": [DIRECTION],
            }
        ]
    }
    if variant is not None:
        variant(raw)
    (root / TENANT).mkdir(parents=True)
    (root / TENANT / "spec.yaml").write_text(yaml.safe_dump(raw, sort_keys=False))


RELAY = "relay_to_depot"


def _relay_direction(raw: dict[str, Any]) -> None:
    """CEG-04: a second direction whose query entity shares the local id property and values."""
    raw["ontology"]["nodes"].append(
        {
            "label": "RelayWindow",
            "managedby": "sync",
            "queryentity": True,
            "matchdirection": RELAY,
            "properties": [{"name": "window_id", "type": "string", "required": True}],
        }
    )
    raw["matchentities"]["candidate"].append({"label": "OrbitalDepot", "matchdirection": RELAY})
    raw["matchentities"]["queryentity"].append({"label": "RelayWindow", "matchdirection": RELAY})
    raw["queryschema"]["matchdirections"].append(RELAY)
    raw["sync"]["endpoints"].append(
        {"path": "/v1/sync/relay-windows", "method": "POST", "batchstrategy": "UNWINDMERGE"}
        | {"targetnode": "RelayWindow", "idproperty": "window_id"}
    )
    raw["ontology"]["edges"].append(
        {
            "type": "CONSIDERED_RELAY",
            "from": "RelayWindow",
            "to": "OrbitalDepot",
            "direction": "DIRECTED",
            "category": "transaction",
            "managedby": "api",
        }
    )
    raw["traversal"]["steps"].append(
        {
            "name": "bind_query_relay",
            "pattern": "(qe:RelayWindow)-[:CONSIDERED_RELAY]->(candidate:OrbitalDepot)",
            "required": False,
            "matchdirections": [RELAY],
        }
    )
    window_dim = next(d for d in raw["scoring"]["dimensions"] if d["name"] == "launch_preference")
    window_dim["matchdirections"] = [DIRECTION]
    raw["scoring"]["dimensions"].append(
        {**window_dim, "name": "relay_preference", "weightkey": "w_relay", "matchdirections": [RELAY]}
    )


async def _wipe(driver: GraphDriver) -> None:
    await driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=TENANT)


@pytest_asyncio.fixture
async def graph(
    graph_driver: GraphDriver, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[GraphDriver, None]:
    monkeypatch.setattr(settings, "outcome_preference_history_enabled", True)
    _write_pack(tmp_path)
    await graph_driver.execute_query(f"CREATE DATABASE `{TENANT}` IF NOT EXISTS WAIT", database="system")
    await _wipe(graph_driver)
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(tmp_path)))
    depots = [
        {"depot_id": "depot-a", "accepts_hazmat": True, "docking_ports": 4, "reliability": 0.9, "community_id": 1},
        {"depot_id": "depot-b", "accepts_hazmat": True, "docking_ports": 4, "reliability": 0.9, "community_id": 2},
    ]
    assert (await handle_sync(TENANT, {"entity_type": "orbital-depots", "batch": depots}))["status"] == "success"
    windows = [{"window_id": "window-1"}, {"window_id": "window-2"}]
    assert (await handle_sync(TENANT, {"entity_type": "launch-windows", "batch": windows}))["status"] == "success"
    yield graph_driver
    await _wipe(graph_driver)
    get_state().reset()


async def _record(window: str, depot: str, outcome: str, **extra: Any) -> dict[str, Any]:
    return await handle_outcomes(
        TENANT,
        {
            "match_id": f"{window}:{depot}",
            "candidate_id": depot,
            "outcome": outcome,
            "fingerprint": {"match_direction": DIRECTION},
            "query_entity_id": window,
            **extra,
        },
    )


async def _history(driver: GraphDriver) -> list[dict[str, Any]]:
    return await driver.execute_query(
        "MATCH (qe:LaunchWindow)-[:RESULTED_IN]->(o:DockingResult) "
        "RETURN qe.window_id AS window, o.candidate_id AS depot, o.outcome_type AS outcome_type, "
        "o.community_id AS community ORDER BY window, depot",
        database=TENANT,
    )


async def test_each_outcome_is_read_back_from_its_own_query_entity(graph: GraphDriver) -> None:
    first = await _record("window-1", "depot-a", "success")
    await _record("window-1", "depot-b", "failure")
    await _record("window-2", "depot-b", "success")

    assert first["preference_history"] == {"query_entity_id": "window-1", "linked_dimensions": ["launch_preference"]}
    assert await _history(graph) == [
        {"window": "window-1", "depot": "depot-a", "outcome_type": "success", "community": 1},
        {"window": "window-1", "depot": "depot-b", "outcome_type": "failure", "community": 2},
        {"window": "window-2", "depot": "depot-b", "outcome_type": "success", "community": 2},
    ]
    # The candidate's own RESULTED_IN edge is still written beside it.
    [row] = await graph.execute_query(
        "MATCH (:OrbitalDepot {depot_id: 'depot-a'})-[:RESULTED_IN]->(o:DockingResult) RETURN count(o) AS n",
        database=TENANT,
    )
    assert row["n"] == 1


async def test_a_replayed_outcome_links_its_query_entity_once(graph: GraphDriver) -> None:
    await _record("window-1", "depot-a", "success", outcome_id="out-replay-1")
    replay = await _record("window-1", "depot-a", "success", outcome_id="out-replay-1")
    assert replay["replayed"] is True
    assert len(await _history(graph)) == 1


async def test_an_unknown_query_entity_links_nothing(graph: GraphDriver) -> None:
    result = await _record("window-9", "depot-a", "success")
    assert result["status"] == "recorded"
    assert result["preference_history"]["linked_dimensions"] == []
    assert await _history(graph) == []


async def test_flag_off_no_outcome_is_reachable_from_a_query_entity(
    graph: GraphDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "outcome_preference_history_enabled", False)
    await _record("window-1", "depot-a", "success")
    assert await _history(graph) == []  # the defect: preference_attention could never read it


async def test_a_replay_naming_another_query_entity_is_refused_and_changes_nothing(graph: GraphDriver) -> None:
    from engine.handlers import ValidationError

    await _record("window-1", "depot-a", "success", outcome_id="out-bound-1")
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        # Same match identity, only the query entity changes.
        await _record("window-2", "depot-a", "success", outcome_id="out-bound-1", match_id="window-1:depot-a")
    assert await _history(graph) == [
        {"window": "window-1", "depot": "depot-a", "outcome_type": "success", "community": 1},
    ]


async def test_a_replay_cannot_add_a_query_entity_to_an_outcome_recorded_without_one(graph: GraphDriver) -> None:
    from engine.handlers import ValidationError

    async def _counts() -> dict[str, Any]:
        [row] = await graph.execute_query(
            "MATCH (o:DockingResult {outcome_id: 'out-unbound-1'}) "
            "OPTIONAL MATCH (qe:LaunchWindow)-[r:RESULTED_IN]->(o) "
            "RETURN count(DISTINCT o) AS outcomes, count(r) AS links, o.query_entity_id AS bound, "
            "o.outcome_type AS outcome_type",
            database=TENANT,
        )
        return row

    first = {"outcome_id": "out-unbound-1", "match_id": "window-1:depot-a", "query_entity_id": None}
    await _record("window-1", "depot-a", "success", **first)
    before = await _counts()
    assert before == {"outcomes": 1, "links": 0, "bound": None, "outcome_type": None}

    with pytest.raises(ValidationError, match="recorded without a query entity"):
        await _record("window-2", "depot-a", "success", **first | {"query_entity_id": "window-2"})
    assert await _counts() == before
    assert await _history(graph) == []

    replay = await _record("window-1", "depot-a", "success", **first)
    assert "preference_history" not in replay
    assert await _counts() == before


async def test_a_replay_keeps_the_community_recorded_with_the_outcome(graph: GraphDriver) -> None:
    await _record("window-1", "depot-a", "success", outcome_id="out-snap-1")
    moved = {"depot_id": "depot-a", "accepts_hazmat": True, "docking_ports": 4, "reliability": 0.9, "community_id": 7}
    await handle_sync(TENANT, {"entity_type": "orbital-depots", "batch": [moved]})
    await _record("window-1", "depot-a", "success", outcome_id="out-snap-1")
    [row] = await _history(graph)
    assert row["community"] == 1


def _reload(graph: GraphDriver, root: Path, variant: Callable[[dict[str, Any]], None]) -> None:
    _write_pack(root, variant)
    get_state().reset()
    init_dependencies(graph, DomainPackLoader(config_path=str(root)))


def _window_dim(raw: dict[str, Any]) -> dict[str, Any]:
    return next(d for d in raw["scoring"]["dimensions"] if d["name"] == "launch_preference")


def _by_region(raw: dict[str, Any], **metadata: Any) -> None:
    depot = next(n for n in raw["ontology"]["nodes"] if n["label"] == "OrbitalDepot")
    depot["properties"].append({"name": "region_id", "type": "int"})
    raw["scoring"]["dimensions"].append(
        {**_window_dim(raw), "name": "by_region", "candidateprop": "region_id", "weightkey": "w_region"}
        | {"defaultweight": 0.0, "metadata": {"success_value": "won", "success_property": "region_outcome", **metadata}}
    )


async def _outcomes(graph: GraphDriver) -> int:
    [row] = await graph.execute_query("MATCH (o:DockingResult) RETURN count(o) AS n", database=TENANT)
    return int(row["n"])


async def test_ceg03_a_success_property_the_outcome_owns_is_refused_and_writes_nothing(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    _reload(graph, tmp_path / "owned", lambda raw: _window_dim(raw)["metadata"].update(success_property="created_at"))
    with pytest.raises(ValidationError, match="outcome identity field"):
        await _record("window-1", "depot-a", "success", outcome_id="out-owned-1")
    assert await _outcomes(graph) == 0


async def test_ceg03_a_community_property_another_dimension_stores_success_in_is_refused(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    _reload(graph, tmp_path / "collide", lambda raw: _by_region(raw, success_property="community_id"))
    with pytest.raises(ValidationError, match="would both write it"):
        await _record("window-1", "depot-a", "success", outcome_id="out-collide-1")
    assert await _outcomes(graph) == 0


async def test_ceg03_two_dimensions_with_disjoint_write_sets_both_record(graph: GraphDriver, tmp_path: Path) -> None:
    _reload(graph, tmp_path / "disjoint", _by_region)
    depot = {"depot_id": "depot-a", "accepts_hazmat": True, "docking_ports": 4, "reliability": 0.9}
    synced = await handle_sync(
        TENANT, {"entity_type": "orbital-depots", "batch": [depot | {"community_id": 1, "region_id": 7}]}
    )
    assert synced["status"] == "success"

    result = await _record("window-1", "depot-a", "success", outcome_id="out-disjoint-1")

    assert result["preference_history"]["linked_dimensions"] == ["launch_preference", "by_region"]
    [row] = await graph.execute_query(
        "MATCH (o:DockingResult {outcome_id: 'out-disjoint-1'}) "
        "RETURN o.outcome_type AS outcome_type, o.region_outcome AS region_outcome, "
        "o.community_id AS community, o.region_id AS region, o.outcome AS outcome",
        database=TENANT,
    )
    assert row == {
        "outcome_type": "success",
        "region_outcome": "won",
        "community": 1,
        "region": 7,
        "outcome": "success",
    }


async def test_ceg04_a_replay_resolving_another_query_entity_with_the_same_id_is_refused(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    _reload(graph, tmp_path / "relay", _relay_direction)
    synced = await handle_sync(TENANT, {"entity_type": "relay-windows", "batch": [{"window_id": "window-1"}]})
    assert synced["status"] == "success"
    first = await _record("window-1", "depot-a", "success", outcome_id="out-relay-1")
    assert first["preference_history"]["linked_dimensions"] == ["launch_preference"]

    async def _bindings() -> list[dict[str, Any]]:
        return await graph.execute_query(
            "MATCH (o:DockingResult {outcome_id: 'out-relay-1'}) "
            "OPTIONAL MATCH (qe)-[r]->(o) WHERE qe:LaunchWindow OR qe:RelayWindow "
            "RETURN [l IN labels(qe) WHERE l IN ['LaunchWindow', 'RelayWindow']] AS labels, count(r) AS links, "
            "o.query_entity_id AS bound_id, o.query_entity_label AS bound_label",
            database=TENANT,
        )

    before = await _bindings()
    assert before == [{"labels": ["LaunchWindow"], "links": 1, "bound_id": "window-1", "bound_label": "LaunchWindow"}]
    # Same local id, same match identity, another direction: another query entity.
    with pytest.raises(ValidationError, match="is already recorded"):
        await _record(
            "window-1", "depot-a", "success", outcome_id="out-relay-1", fingerprint={"match_direction": RELAY}
        )
    assert await _bindings() == before


async def test_ceg04_a_binding_without_a_stored_label_replays_only_in_its_own_direction(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    _reload(graph, tmp_path / "legacy", _relay_direction)
    synced = await handle_sync(TENANT, {"entity_type": "relay-windows", "batch": [{"window_id": "window-1"}]})
    assert synced["status"] == "success"
    await _record("window-1", "depot-a", "success", outcome_id="out-legacy-1")
    # An outcome bound before the label was stored (#577's writer): raw Cypher models it.
    await graph.execute_write(
        cypher="MATCH (o:DockingResult {outcome_id: 'out-legacy-1'}) REMOVE o.query_entity_label",
        parameters={},
        database=TENANT,
    )

    with pytest.raises(ValidationError, match="is already recorded"):
        await _record(
            "window-1", "depot-a", "success", outcome_id="out-legacy-1", fingerprint={"match_direction": RELAY}
        )
    replay = await _record("window-1", "depot-a", "success", outcome_id="out-legacy-1")

    assert replay["preference_history"]["linked_dimensions"] == ["launch_preference"]
    [row] = await graph.execute_query(
        "MATCH (o:DockingResult {outcome_id: 'out-legacy-1'}) "
        "OPTIONAL MATCH (r:RelayWindow)-[x]->(o) "
        "RETURN o.query_entity_label AS label, count(x) AS relay_links",
        database=TENANT,
    )
    assert row == {"label": "LaunchWindow", "relay_links": 0}


def _counterfactuals(raw: dict[str, Any]) -> None:
    raw["counterfactual"] = {"enabled": True, "max_scenarios_per_outcome": 3, "min_confidence": 0.3}


async def test_ceg14_a_success_property_the_counterfactual_claim_owns_is_refused(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    def claimed(raw: dict[str, Any]) -> None:
        _counterfactuals(raw)
        _window_dim(raw)["metadata"]["success_property"] = "counterfactual_generated_at"

    _reload(graph, tmp_path / "cf-claimed", claimed)
    with pytest.raises(ValidationError, match="outcome identity field"):
        await _record("window-1", "depot-a", "failure", outcome_id="out-cf-claimed-1")
    assert await _outcomes(graph) == 0


async def test_ceg14_preference_history_never_satisfies_the_counterfactual_claim(
    graph: GraphDriver, tmp_path: Path
) -> None:
    _reload(graph, tmp_path / "cf", _counterfactuals)

    def _fingerprint(dims: list[str], weights: dict[str, float]) -> dict[str, Any]:
        return {"match_direction": DIRECTION, "active_dimensions": dims, "dimension_weights": weights}

    # Two positives in the direction share a dimension the negative lacks: a contrast to generate from.
    positives = [(["price", "geo"], {"price": 0.5, "geo": 0.5}), (["price", "geo"], {"price": 0.6, "geo": 0.4})]
    for n, (dims, weights) in enumerate(positives):
        await _record(
            "window-2", "depot-b", "success", outcome_id=f"out-cf-p{n}", fingerprint=_fingerprint(dims, weights)
        )

    result = await _record(
        "window-1", "depot-a", "failure", outcome_id="out-cf-neg", fingerprint=_fingerprint(["price"], {"price": 0.2})
    )

    assert result["preference_history"]["linked_dimensions"] == ["launch_preference"]
    [row] = await graph.execute_query(
        "MATCH (o:DockingResult {outcome_id: 'out-cf-neg'}) "
        "OPTIONAL MATCH (cs:CounterfactualScenario {actual_outcome: 'out-cf-neg'}) "
        "RETURN o.counterfactual_generated_at IS NOT NULL AS generated, count(cs) AS scenarios, "
        "o.outcome_type AS outcome_type",
        database=TENANT,
    )
    assert row["generated"] is True
    assert row["scenarios"] > 0
    assert row["outcome_type"] == "failure"


EXPRESS = "express_window_to_depot"


def _express_direction(raw: dict[str, Any]) -> None:
    """CEG-15: a second direction sharing the LaunchWindow query label, with its own dimension and relation."""
    raw["matchentities"]["candidate"].append({"label": "OrbitalDepot", "matchdirection": EXPRESS})
    raw["matchentities"]["queryentity"].append({"label": "LaunchWindow", "matchdirection": EXPRESS})
    raw["queryschema"]["matchdirections"].append(EXPRESS)
    raw["traversal"]["steps"][0]["matchdirections"].append(EXPRESS)
    window_dim = _window_dim(raw)
    window_dim["matchdirections"] = [DIRECTION]
    express_dim = {**window_dim, "name": "express_preference", "weightkey": "w_express"}
    express_dim |= {"matchdirections": [EXPRESS], "defaultweight": 0.0}
    express_dim["metadata"] = {"success_value": "success", "success_property": "express_outcome"}
    express_dim["metadata"] |= {"outcome_relation": "EXPRESS_RESULT"}
    raw["scoring"]["dimensions"].append(express_dim)


async def test_ceg15_a_replay_under_another_direction_sharing_the_query_label_is_refused(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    _reload(graph, tmp_path / "express", _express_direction)
    express = EXPRESS
    first = await _record("window-1", "depot-a", "success", outcome_id="out-express-1")
    assert first["preference_history"]["linked_dimensions"] == ["launch_preference"]

    async def _state() -> dict[str, Any]:
        [row] = await graph.execute_query(
            "MATCH (o:DockingResult {outcome_id: 'out-express-1'}) "
            "OPTIONAL MATCH (:LaunchWindow)-[x:EXPRESS_RESULT]->(o) "
            "RETURN count(x) AS express_links, o.express_outcome AS express_outcome, "
            "o.query_entity_label AS label, o.query_entity_id AS id, o.match_direction AS direction",
            database=TENANT,
        )
        return row

    before = await _state()
    assert before == {"express_links": 0, "express_outcome": None, "label": "LaunchWindow", "id": "window-1"} | {
        "direction": DIRECTION
    }
    with pytest.raises(ValidationError, match="under match direction"):
        await _record(
            "window-1", "depot-a", "success", outcome_id="out-express-1", fingerprint={"match_direction": express}
        )
    assert await _state() == before
    # The same-direction replay is still a no-op.
    replay = await _record("window-1", "depot-a", "success", outcome_id="out-express-1")
    assert replay.get("replayed") is True
    assert await _state() == before


def _no_express_dimension(raw: dict[str, Any]) -> None:
    """The shared-label express direction, with no preference dimension: its history plan is empty."""
    _express_direction(raw)
    raw["scoring"]["dimensions"] = [d for d in raw["scoring"]["dimensions"] if d["name"] != "express_preference"]


def _remapped(raw: dict[str, Any]) -> None:
    """A later pack revision that maps the window direction to RelayWindow instead of LaunchWindow."""
    _relay_direction(raw)
    raw["matchentities"]["queryentity"] = [
        {"label": "RelayWindow", "matchdirection": DIRECTION},
        {"label": "RelayWindow", "matchdirection": RELAY},
    ]
    next(s for s in raw["traversal"]["steps"] if s["name"] == "bind_query_relay")["matchdirections"].append(DIRECTION)


async def test_ceg15_a_replay_into_a_direction_without_a_history_plan_is_refused(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    _reload(graph, tmp_path / "no-express", _no_express_dimension)
    await _record("window-1", "depot-a", "success", outcome_id="out-noplan-1")
    with pytest.raises(ValidationError, match="under match direction"):
        await _record(
            "window-1", "depot-a", "success", outcome_id="out-noplan-1", fingerprint={"match_direction": EXPRESS}
        )
    [row] = await graph.execute_query(
        "MATCH (o:DockingResult {outcome_id: 'out-noplan-1'}) RETURN o.match_direction AS direction, count(*) AS n",
        database=TENANT,
    )
    assert row == {"direction": DIRECTION, "n": 1}


async def test_ceg04_a_legacy_binding_is_not_relabelled_by_a_remapped_pack_revision(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    await _record("window-1", "depot-a", "success", outcome_id="out-remap-1")
    # An outcome bound before the label was stored (#577's writer): raw Cypher models it.
    await graph.execute_write(
        cypher="MATCH (o:DockingResult {outcome_id: 'out-remap-1'}) REMOVE o.query_entity_label",
        parameters={},
        database=TENANT,
    )
    _reload(graph, tmp_path / "remapped", _remapped)
    synced = await handle_sync(TENANT, {"entity_type": "relay-windows", "batch": [{"window_id": "window-1"}]})
    assert synced["status"] == "success"

    # The current mapping says RelayWindow, but no RelayWindow node links to the outcome: refused.
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await _record("window-1", "depot-a", "success", outcome_id="out-remap-1")
    [row] = await graph.execute_query(
        "MATCH (o:DockingResult {outcome_id: 'out-remap-1'}) "
        "OPTIONAL MATCH (r:RelayWindow)-->(o) "
        "RETURN o.query_entity_label AS label, count(r) AS relay_links",
        database=TENANT,
    )
    assert row == {"label": None, "relay_links": 0}


def _external_id(raw: dict[str, Any]) -> None:
    """A later pack revision that moves LaunchWindow's id from window_id to external_id."""
    window = next(n for n in raw["ontology"]["nodes"] if n["label"] == "LaunchWindow")
    window["properties"].append({"name": "external_id", "type": "string"})
    next(e for e in raw["sync"]["endpoints"] if e.get("targetnode") == "LaunchWindow")["idproperty"] = "external_id"


async def test_ceg04_a_replay_whose_id_property_moved_is_refused_and_links_nothing(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    await _record("window-1", "depot-a", "success", outcome_id="out-moved-1")
    _reload(graph, tmp_path / "external-id", _external_id)
    # Another window whose external_id holds the value the outcome was recorded under.
    synced = await handle_sync(
        TENANT, {"entity_type": "launch-windows", "batch": [{"window_id": "window-9", "external_id": "window-1"}]}
    )
    assert synced["status"] == "success"

    # Same id value and label, but window-1 now resolves through external_id to another node: refused.
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await _record("window-1", "depot-a", "success", outcome_id="out-moved-1")
    rows = await graph.execute_query(
        "MATCH (w:LaunchWindow)-->(o:DockingResult {outcome_id: 'out-moved-1'}) "
        "RETURN w.window_id AS window, o.query_entity_property AS property",
        database=TENANT,
    )
    assert rows == [{"window": "window-1", "property": "window_id"}]


async def test_ceg04_a_binding_recorded_before_its_id_property_replays_from_link_evidence(
    graph: GraphDriver,
) -> None:
    await _record("window-1", "depot-a", "success", outcome_id="out-noprop-1")
    # An outcome bound before the id property was stored: raw Cypher models that writer.
    await graph.execute_write(
        cypher="MATCH (o:DockingResult {outcome_id: 'out-noprop-1'}) REMOVE o.query_entity_property",
        parameters={},
        database=TENANT,
    )
    replay = await _record("window-1", "depot-a", "success", outcome_id="out-noprop-1")
    assert replay["preference_history"]["query_entity_id"] == "window-1"
    [row] = await graph.execute_query(
        "MATCH (o:DockingResult {outcome_id: 'out-noprop-1'}) RETURN o.query_entity_property AS property",
        database=TENANT,
    )
    assert row == {"property": "window_id"}


def _depot_as_query(raw: dict[str, Any]) -> None:
    """A later pack revision that maps the window direction's query entity to the candidate label."""
    raw["matchentities"]["queryentity"] = [{"label": "OrbitalDepot", "matchdirection": DIRECTION}]
    raw["ontology"]["edges"].append(
        {
            "type": "RELAYS_TO",
            "from": "OrbitalDepot",
            "to": "OrbitalDepot",
            "direction": "DIRECTED",
            "category": "transaction",
            "managedby": "api",
        }
    )
    raw["traversal"]["steps"] = [
        {
            "name": "bind_query_depot",
            "pattern": "(qe:OrbitalDepot)-[:RELAYS_TO]->(candidate:OrbitalDepot)",
            "required": False,
            "matchdirections": [DIRECTION],
        }
    ]


async def test_ceg04_the_outcomes_candidate_edge_never_relabels_a_legacy_binding(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    # The query id equals the candidate id: the candidate's RESULTED_IN edge links
    # (:OrbitalDepot {depot_id: 'depot-a'}) to the outcome.
    await _record("depot-a", "depot-a", "success", outcome_id="out-cand-1")
    await graph.execute_write(
        cypher="MATCH (o:DockingResult {outcome_id: 'out-cand-1'}) REMOVE o.query_entity_label, o.query_entity_property",
        parameters={},
        database=TENANT,
    )
    _reload(graph, tmp_path / "depot-query", _depot_as_query)

    # The candidate edge cannot be told apart from a query-entity link: refused, nothing relabelled.
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await _record("depot-a", "depot-a", "success", outcome_id="out-cand-1")
    [row] = await graph.execute_query(
        "MATCH (o:DockingResult {outcome_id: 'out-cand-1'}) "
        "OPTIONAL MATCH (d:OrbitalDepot)-->(o) "
        "RETURN o.query_entity_label AS label, o.query_entity_property AS property, count(d) AS depot_links",
        database=TENANT,
    )
    assert row == {"label": None, "property": None, "depot_links": 1}


async def test_ceg04_a_candidate_carrying_the_query_label_never_backfills_the_id_property(
    graph: GraphDriver, tmp_path: Path
) -> None:
    from engine.handlers import ValidationError

    # window-x is not in the graph: the only edge into the outcome is the candidate's.
    await _record("window-x", "depot-a", "success", outcome_id="out-lbl-1")
    await graph.execute_write(
        cypher="MATCH (o:DockingResult {outcome_id: 'out-lbl-1'}) REMOVE o.query_entity_property",
        parameters={},
        database=TENANT,
    )
    # A foreign writer gives the candidate the query label and, under the property a later
    # revision makes the id, the stored query id: raw Cypher models that writer.
    await graph.execute_write(
        cypher="MATCH (d:OrbitalDepot {depot_id: 'depot-a'}) SET d:LaunchWindow, d.external_id = 'window-x'",
        parameters={},
        database=TENANT,
    )
    _reload(graph, tmp_path / "external-id", _external_id)

    # The candidate edge is the only evidence, and it cannot identify the query entity: refused.
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await _record("window-x", "depot-a", "success", outcome_id="out-lbl-1")
    [row] = await graph.execute_query(
        "MATCH (o:DockingResult {outcome_id: 'out-lbl-1'}) "
        "OPTIONAL MATCH (w:LaunchWindow)-[r]->(o) "
        "RETURN o.query_entity_property AS property, count(r) AS window_edges",
        database=TENANT,
    )
    assert row == {"property": None, "window_edges": 1}


async def test_ceg04_a_replay_whose_query_id_also_names_the_candidate_is_refused_and_links_nothing(
    graph: GraphDriver,
) -> None:
    from engine.handlers import ValidationError

    await _record("window-1", "depot-a", "success", outcome_id="out-dup-1")

    async def _edges() -> dict[str, int]:
        rows = await graph.execute_query(
            "MATCH (o:DockingResult {outcome_id: 'out-dup-1'}) "
            "OPTIONAL MATCH (w:LaunchWindow {window_id: 'window-1'})-[rw]->(o) WHERE NOT w:OrbitalDepot "
            "WITH o, count(rw) AS window_edges "
            "OPTIONAL MATCH (d:OrbitalDepot {depot_id: 'depot-a'})-[rd]->(o) "
            "RETURN window_edges, count(rd) AS depot_edges",
            database=TENANT,
        )
        return rows[0]

    before = await _edges()
    assert before == {"window_edges": 1, "depot_edges": 1}  # the history edge and the candidate edge
    # A foreign writer gives the candidate the query label and the same id value: window_id has
    # no uniqueness constraint, so the history MATCH would now see two LaunchWindow nodes.
    await graph.execute_write(
        cypher="MATCH (d:OrbitalDepot {depot_id: 'depot-a'}) SET d:LaunchWindow, d.window_id = 'window-1'",
        parameters={},
        database=TENANT,
    )

    with pytest.raises(ValidationError, match="does not resolve to exactly one node"):
        await _record("window-1", "depot-a", "success", outcome_id="out-dup-1")
    assert await _edges() == before
