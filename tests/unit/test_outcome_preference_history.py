"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, outcomes, scoring, feedback]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_outcome_preference_history.py
L8 item 3, producer side: ``handle_outcomes`` writes the outcome history in the
shape ``preference_attention`` reads — ``(qe)-[outcome_relation]->(o)`` with the
outcome under the dimension's success property and the candidate's community
on the outcome node — when the payload names ``query_entity_id``. Statement
shape and refusals without Neo4j.
"""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import MagicMock

import pytest
import yaml

from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.handlers import ExecutionError, ValidationError, handle_outcomes, init_dependencies
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT

pytestmark = pytest.mark.unit

TENANT = "orbital-preference"
DIRECTION = "window_to_depot"


def _raw(**metadata: Any) -> dict[str, Any]:
    raw = yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml").read_text())
    raw["domain"]["id"] = TENANT
    nodes = {n["label"]: n for n in raw["ontology"]["nodes"]}
    nodes["OrbitalDepot"]["properties"].append({"name": "community_id", "type": "int"})
    raw["scoring"]["dimensions"].append(
        {
            "name": "launch_preference",
            "source": "computed",
            "computation": "preference_attention",
            "candidateprop": "community_id",
            "weightkey": "w_preference",
            "defaultweight": 0.1,
            "metadata": {"success_value": "success", "success_property": "outcome_type", **metadata},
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
    return raw


def _spec(raw: dict[str, Any] | None = None) -> DomainSpec:
    return DomainSpec.model_validate(raw if raw is not None else _raw())


class _Result:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def data(self) -> list[dict[str, Any]]:
        return self._rows


class _Graph:
    """Records every statement, in or out of a transaction; keeps each outcome's bound query entity."""

    def __init__(self, linked: int = 1, fail_history: bool = False) -> None:
        self.calls: list[tuple[str, dict[str, Any], str | None]] = []
        self.transactions = 0
        self.bound: dict[str, Any] = {}
        self.outcomes: dict[str, dict[str, Any]] = {}
        # outcome_id -> {(query label, query id)} that link to it (the history MERGEs).
        self.links: dict[str, set[tuple[str, Any]]] = {}
        # outcome_id -> {(label, id)} of linking nodes that also carry the outcome's candidate id.
        self.candidate_links: dict[str, set[tuple[str, Any]]] = {}
        # The replay guard's verdict: by default the query entity resolves to one non-candidate node.
        self.guard: dict[str, Any] = {"resolvable": True, "matched_count": 1}
        self._linked = linked
        self._fail_history = fail_history

    def _answer(self, cypher: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        if "CREATE (o:" in cypher:
            return [{"outcome_id": parameters["outcome_id"]}]
        if "MERGE (o:" in cypher:
            # The keyed writer: the first write creates, a later one replays the stored identity.
            created = parameters["outcome_id"] not in self.outcomes
            stored = self.outcomes.setdefault(parameters["outcome_id"], dict(parameters))
            row = {"outcome_id": parameters["outcome_id"], "created": created}
            return [
                row
                | {
                    f"stored_{name}": stored.get(name)
                    for name in ("match_id", "candidate_id", "outcome", "tenant", "match_direction")
                }
            ]
        if "o.query_entity_id AS prior" in cypher:
            # The binding is the resolved query entity: its label, id and id property (CEG-04).
            key = parameters["outcome_id"]
            label, entity_id, prop = (
                parameters["query_entity_label"],
                parameters["query_entity_id"],
                parameters["query_entity_property"],
            )
            prior = self.bound.get(key)
            stored = self.outcomes.get(key, {})
            if (
                prior
                and None in (prior[0], prior[2])
                and prior[0] in (None, label)
                and stored.get("match_direction") == parameters["match_direction"]
                and (label, prior[1]) in self.links.get(key, set())
                and prior[1] != stored.get("candidate_id")
                and (label, prior[1]) not in self.candidate_links.get(key, set())
            ):
                # A legacy binding resolves only from the link its first write made.
                prior = self.bound[key] = (label, prior[1], prop)
            self.bound.setdefault(key, (label, entity_id, prop))
            return [
                {
                    "prior": prior[1] if prior else None,
                    "prior_label": prior[0] if prior else None,
                    "prior_property": prior[2] if prior else None,
                    "prior_direction": stored.get("match_direction") if prior else None,
                }
            ]
        if "AS resolvable" in cypher:
            return [dict(self.guard)]
        if "MERGE (qe)" in cypher:
            if self._fail_history:
                raise RuntimeError("history write lost its connection")
            import re

            label = re.search(r"MATCH \(qe:(\w+)\)", cypher).group(1)  # type: ignore[union-attr]
            self.links.setdefault(parameters["outcome_id"], set()).add((label, parameters["query_entity_id"]))
            return [{"linked": self._linked}]
        return []

    async def execute_query(
        self, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None, **_: Any
    ) -> list[dict[str, Any]]:
        parameters = parameters or {}
        self.calls.append((cypher, parameters, database))
        return self._answer(cypher, parameters)

    async def execute_write(self, work: Any, *, database: str | None = None) -> Any:
        self.transactions += 1
        graph = self

        class _Tx:
            async def run(self, cypher: str, parameters: dict[str, Any]) -> _Result:
                graph.calls.append((cypher, parameters, database))
                return _Result(graph._answer(cypher, parameters))

        # A refused or failed transaction rolls back: the binding and outcomes it wrote vanish.
        bound, outcomes, links = dict(self.bound), dict(self.outcomes), {k: set(v) for k, v in self.links.items()}
        try:
            return await work(_Tx())
        except BaseException:
            self.bound, self.outcomes, self.links = bound, outcomes, links
            raise


def _wire(spec: DomainSpec, graph: _Graph) -> _Graph:
    loader = MagicMock()
    loader.load_domain.return_value = spec
    loader.list_domains.return_value = [spec.domain.id]
    init_dependencies(graph, loader)  # type: ignore[arg-type]
    return graph


@pytest.fixture(autouse=True)
def _on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "outcome_preference_history_enabled", True)
    monkeypatch.setattr(settings, "feedback_enabled", False)
    monkeypatch.delenv("TENANT_ALLOWLIST", raising=False)


def _payload(**extra: Any) -> dict[str, Any]:
    return {
        "match_id": "m-1",
        "candidate_id": "depot-1",
        "outcome": "success",
        "fingerprint": {"match_direction": DIRECTION},
        "query_entity_id": "window-1",
        **extra,
    }


def _history(graph: _Graph) -> list[tuple[str, dict[str, Any], str | None]]:
    return [call for call in graph.calls if "MERGE (qe)" in call[0]]


async def test_the_outcome_is_linked_from_the_query_entity_in_the_read_shape() -> None:
    graph = _wire(_spec(), _Graph())
    result = await handle_outcomes(TENANT, _payload())

    [(cypher, parameters, database)] = _history(graph)
    assert database == TENANT
    assert "MATCH (o:DockingResult {outcome_id: $outcome_id})" in cypher
    assert "MATCH (qe:LaunchWindow) WHERE qe.window_id = $query_entity_id" in cypher
    assert "(c:OrbitalDepot AND c.depot_id = $candidate_id)" in cypher
    assert "MERGE (qe)-[:RESULTED_IN]->(o)" in cypher
    assert (
        "SET o.outcome_type = CASE WHEN $outcome = 'success' THEN $success_value ELSE $outcome END, "
        "o.community_id = coalesce(o.community_id, c.community_id)"
    ) in cypher
    assert parameters == {
        "outcome_id": result["outcome_id"],
        "outcome": "success",
        "candidate_id": "depot-1",
        "query_entity_id": "window-1",
        "success_value": "success",
        "query_entity_label": "LaunchWindow",
        "query_entity_property": "window_id",
    }
    assert result["preference_history"] == {"query_entity_id": "window-1", "linked_dimensions": ["launch_preference"]}
    # The outcome node itself is written first, unchanged.
    assert graph.calls.index(_history(graph)[0]) > next(i for i, c in enumerate(graph.calls) if "CREATE (o:" in c[0])


async def test_declared_metadata_names_the_relation_and_both_community_properties() -> None:
    raw = _raw(outcome_relation="CHOSE", outcome_community_property="chosen_community")
    raw["ontology"]["edges"].append(
        {
            "type": "CHOSE",
            "from": "LaunchWindow",
            "to": "OrbitalDepot",
            "direction": "DIRECTED",
            "category": "transaction",
            "managedby": "api",
        }
    )
    graph = _wire(_spec(raw), _Graph())
    await handle_outcomes(TENANT, _payload())
    [(cypher, _params, _db)] = _history(graph)
    assert "MERGE (qe)-[:CHOSE]->(o)" in cypher
    assert "o.chosen_community = coalesce(o.chosen_community, c.community_id)" in cypher


async def test_a_query_entity_that_is_not_in_the_graph_links_nothing() -> None:
    _wire(_spec(), _Graph(linked=0))
    result = await handle_outcomes(TENANT, _payload())
    assert result["preference_history"]["linked_dimensions"] == []


async def test_no_query_entity_id_writes_no_history() -> None:
    graph = _wire(_spec(), _Graph())
    payload = _payload()
    del payload["query_entity_id"]
    result = await handle_outcomes(TENANT, payload)
    assert _history(graph) == []
    assert "preference_history" not in result


async def test_a_pack_without_preference_attention_writes_no_history() -> None:
    raw = yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml").read_text())
    raw["domain"]["id"] = TENANT
    graph = _wire(_spec(raw), _Graph())
    result = await handle_outcomes(TENANT, _payload())
    assert _history(graph) == []
    assert "preference_history" not in result


@pytest.mark.parametrize("bad", ["", True, 1.5, {"id": 1}, 2**63, -(2**63) - 1])
async def test_a_malformed_query_entity_id_is_refused_before_anything_is_written(bad: Any) -> None:
    graph = _wire(_spec(), _Graph())
    with pytest.raises(ValidationError, match="query_entity_id"):
        await handle_outcomes(TENANT, _payload(query_entity_id=bad))
    assert graph.calls == []


async def test_an_outcome_node_the_writer_does_not_write_is_refused_before_anything_is_written() -> None:
    graph = _wire(_spec(_raw(outcome_node="LaunchResult")), _Graph())
    with pytest.raises(ValidationError, match="reads outcome node 'LaunchResult'"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


async def test_an_ambiguous_query_entity_label_is_refused() -> None:
    raw = copy.deepcopy(_raw())
    raw["matchentities"]["queryentity"].append({"label": "OrbitClass", "matchdirection": DIRECTION})
    graph = _wire(_spec(raw), _Graph())
    with pytest.raises(ValidationError, match="one query entity label"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


async def test_flag_off_the_query_entity_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "outcome_preference_history_enabled", False)
    graph = _wire(_spec(), _Graph())
    result = await handle_outcomes(TENANT, _payload())
    assert _history(graph) == []
    assert "preference_history" not in result


async def test_the_outcome_and_its_history_commit_in_one_transaction() -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload())
    assert graph.transactions == 1
    statements = [c[0] for c in graph.calls]
    assert any("CREATE (o:" in c for c in statements)
    assert any("MERGE (qe)" in c for c in statements)


async def test_a_history_failure_fails_the_whole_write_so_a_plain_retry_is_a_first_write() -> None:
    graph = _wire(_spec(), _Graph(fail_history=True))
    with pytest.raises(ExecutionError, match="Outcome write failed"):
        await handle_outcomes(TENANT, _payload())
    # Everything ran in the one transaction that failed (a real driver rolls it back),
    # so no outcome is left committed without its history and nothing after it ran.
    assert graph.transactions == 1
    assert all(database == TENANT for _c, _p, database in graph.calls)


async def test_a_replay_naming_another_query_entity_is_refused() -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1", query_entity_id="window-2"))
    # The unchanged replay is accepted and re-links the same entity.
    result = await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert result["preference_history"]["query_entity_id"] == "window-1"
    assert graph.bound == {"out-1": ("LaunchWindow", "window-1", "window_id")}


async def test_no_applicable_dimension_needs_no_unambiguous_query_label() -> None:
    raw = yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml").read_text())
    raw["domain"]["id"] = TENANT
    raw["matchentities"]["queryentity"].append({"label": "OrbitClass", "matchdirection": DIRECTION})
    graph = _wire(_spec(raw), _Graph())
    payload = _payload()
    payload["fingerprint"] = {}
    result = await handle_outcomes(TENANT, payload)
    assert result["status"] == "recorded"
    assert _history(graph) == []


async def test_with_declared_community_off_the_history_writes_the_property_the_reader_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "preference_attention_declared_community_enabled", False)
    graph = _wire(_spec(_raw(outcome_community_property="chosen_community")), _Graph())
    await handle_outcomes(TENANT, _payload())
    [(cypher, _params, _db)] = _history(graph)
    assert "o.community_id = coalesce(o.community_id, c.community_id)" in cypher


async def test_a_success_is_stored_as_the_declared_success_value() -> None:
    graph = _wire(_spec(_raw(success_value="approved")), _Graph())
    await handle_outcomes(TENANT, _payload())
    [(_cypher, parameters, _db)] = _history(graph)
    assert parameters["success_value"] == "approved"


@pytest.mark.parametrize("bad", ["failure", "partial"])
async def test_a_success_value_naming_a_non_success_is_refused_before_anything_is_written(bad: str) -> None:
    graph = _wire(_spec(_raw(success_value=bad)), _Graph())
    with pytest.raises(ValidationError, match="not a success"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


@pytest.mark.parametrize("reserved", ["outcome", "match_id", "candidate_id", "tenant", "outcome_id", "query_entity_id"])
async def test_a_success_property_naming_an_outcome_identity_field_is_refused_before_anything_is_written(
    reserved: str,
) -> None:
    graph = _wire(_spec(_raw(success_property=reserved)), _Graph())
    with pytest.raises(ValidationError, match="outcome identity field"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


async def test_a_community_property_naming_an_outcome_identity_field_is_refused_before_anything_is_written() -> None:
    graph = _wire(_spec(_raw(outcome_community_property="match_id")), _Graph())
    with pytest.raises(ValidationError, match="outcome identity field"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


def _with_second_dimension(raw: dict[str, Any], **metadata: Any) -> dict[str, Any]:
    raw["scoring"]["dimensions"].append(
        {
            "name": "launch_preference_b",
            "source": "computed",
            "computation": "preference_attention",
            "candidateprop": "community_id",
            "weightkey": "w_preference_b",
            "defaultweight": 0.0,
            "metadata": {"success_value": "success", "success_property": "outcome_type", **metadata},
        }
    )
    return raw


async def test_two_dimensions_sharing_a_success_property_with_different_values_are_refused() -> None:
    graph = _wire(_spec(_with_second_dimension(_raw(), success_value="approved")), _Graph())
    with pytest.raises(ValidationError, match="different success_values"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


async def test_two_dimensions_sharing_a_success_property_and_value_both_link() -> None:
    graph = _wire(_spec(_with_second_dimension(_raw())), _Graph())
    response = await handle_outcomes(TENANT, _payload())
    assert len(_history(graph)) == 2
    assert response["preference_history"]["linked_dimensions"] == ["launch_preference", "launch_preference_b"]


@pytest.mark.parametrize("missing", ["", "   ", None])
async def test_a_missing_or_empty_success_value_is_refused_before_anything_is_written(missing: Any) -> None:
    raw = _raw()
    raw["scoring"]["dimensions"][-1]["metadata"]["success_value"] = missing
    if missing is None:
        del raw["scoring"]["dimensions"][-1]["metadata"]["success_value"]
    graph = _wire(_spec(raw), _Graph())
    with pytest.raises(ValidationError, match="no non-empty success_value"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


async def test_a_replay_cannot_add_a_query_entity_to_an_outcome_recorded_without_one() -> None:
    graph = _wire(_spec(), _Graph())
    first = _payload(outcome_id="out-1")
    del first["query_entity_id"]
    await handle_outcomes(TENANT, first)
    assert graph.bound == {}

    with pytest.raises(ValidationError, match="recorded without a query entity"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1", query_entity_id="window-2"))
    assert graph.bound == {}
    assert _history(graph) == []

    # Replaying it as it was first written is still accepted and writes no history.
    result = await handle_outcomes(TENANT, first)
    assert "preference_history" not in result
    assert graph.bound == {}
    assert _history(graph) == []


# ── CEG-03: the history write set never touches a property the outcome owns ────


def _assigned_outcome_properties(cypher: str) -> set[str]:
    import re

    assigned = set(re.findall(r"\bo\.([A-Za-z_][A-Za-z0-9_]*)\s*=", cypher))
    for pattern in re.findall(r"(?:CREATE|MERGE) \(o:\w+ \{(.*?)\}\)", cypher, re.S):
        assigned |= set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*:", pattern))
    return assigned


@pytest.mark.parametrize("keyed", [False, True], ids=["create", "keyed-merge"])
def test_every_property_an_outcome_writer_sets_is_reserved(keyed: bool) -> None:
    from engine.handlers import _PREFERENCE_RESERVED_OUTCOME_FIELDS, _build_outcome_write

    cypher, _ = _build_outcome_write(
        _spec(),
        TENANT,
        outcome_id="out-1",
        match_id="m-1",
        candidate_id="depot-1",
        outcome="success",
        value=None,
        fingerprint={"match_direction": DIRECTION},
        create_resulted_in=True,
        keyed=keyed,
    )
    assigned = _assigned_outcome_properties(cypher)
    assert {"outcome_id", "created_at"} <= assigned
    assert assigned <= _PREFERENCE_RESERVED_OUTCOME_FIELDS


@pytest.mark.parametrize(
    "owned",
    ["created_at", "value", "domain_id", "match_direction", "propagated_at", "counterfactual_generated_at"],
)
async def test_a_success_property_naming_any_outcome_owned_property_is_refused(owned: str) -> None:
    graph = _wire(_spec(_raw(success_property=owned, success_value="won")), _Graph())
    with pytest.raises(ValidationError, match="outcome identity field"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


def _dimension(name: str, **metadata: Any) -> dict[str, Any]:
    return {
        "name": name,
        "source": "computed",
        "computation": "preference_attention",
        "candidateprop": metadata.pop("candidateprop", "community_id"),
        "weightkey": f"w_{name}",
        "defaultweight": 0.0,
        "metadata": {"success_value": "success", "success_property": "outcome_type", **metadata},
    }


async def test_one_dimensions_community_property_cannot_be_anothers_success_property() -> None:
    raw = _raw()
    raw["scoring"]["dimensions"].append(_dimension("other", success_property="cluster_seen"))
    raw["scoring"]["dimensions"][-2]["metadata"]["outcome_community_property"] = "cluster_seen"
    graph = _wire(_spec(raw), _Graph())
    with pytest.raises(ValidationError, match="would both write it"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


async def test_one_community_property_fed_from_two_candidate_properties_is_refused() -> None:
    raw = _raw()
    nodes = {n["label"]: n for n in raw["ontology"]["nodes"]}
    nodes["OrbitalDepot"]["properties"].append({"name": "region_id", "type": "int"})
    raw["scoring"]["dimensions"].append(
        _dimension("by_region", candidateprop="region_id", outcome_community_property="community_id")
    )
    graph = _wire(_spec(raw), _Graph())
    with pytest.raises(ValidationError, match="would both write it"):
        await handle_outcomes(TENANT, _payload())
    assert graph.calls == []


async def test_two_dimensions_with_disjoint_write_sets_both_link() -> None:
    raw = _raw()
    nodes = {n["label"]: n for n in raw["ontology"]["nodes"]}
    nodes["OrbitalDepot"]["properties"].append({"name": "region_id", "type": "int"})
    raw["scoring"]["dimensions"].append(
        _dimension("by_region", candidateprop="region_id", success_property="region_outcome", success_value="won")
    )
    graph = _wire(_spec(raw), _Graph())
    result = await handle_outcomes(TENANT, _payload())
    assert result["preference_history"]["linked_dimensions"] == ["launch_preference", "by_region"]
    assert len(_history(graph)) == 2


# ── CEG-04: the binding is the resolved query entity, not its local id ─────────


async def test_a_replay_whose_query_entity_resolves_under_another_label_is_refused() -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    # The same local id bound under another label: another entity.
    graph.bound["out-1"] = ("OrbitClass", "window-1", "window_id")
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert graph.bound["out-1"] == ("OrbitClass", "window-1", "window_id")


async def test_a_binding_recorded_before_labels_were_stored_replays_in_its_own_direction() -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    graph.bound["out-1"] = (None, "window-1", None)  # written by the implementation that stored no label
    result = await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert result["preference_history"]["query_entity_id"] == "window-1"
    assert graph.bound["out-1"] == ("LaunchWindow", "window-1", "window_id")


# ── CEG-14: every subsystem that claims the outcome node owns its properties ───


def test_every_property_another_outcome_owner_claims_is_reserved() -> None:
    """The propagation and counterfactual claims alias the outcome node ``claim``."""
    import inspect
    import re

    from engine.causal import counterfactual
    from engine.feedback import score_propagator
    from engine.handlers import _PREFERENCE_RESERVED_OUTCOME_FIELDS

    claimed: set[str] = set()
    for owner in (counterfactual, score_propagator):
        claimed |= set(re.findall(r"\bclaim\.([A-Za-z_][A-Za-z0-9_]*)\s*=", inspect.getsource(owner)))
        claimed |= set(re.findall(r"(?:SET|REMOVE) claim\.([A-Za-z_][A-Za-z0-9_]*)", inspect.getsource(owner)))
    assert {"counterfactual_generated_at", "_counterfactual_lock", "propagated_at", "_propagation_lock"} <= claimed
    assert claimed <= _PREFERENCE_RESERVED_OUTCOME_FIELDS


# ── CEG-15: the binding carries the outcome's direction ────────────────────────


def _express_direction(raw: dict[str, Any]) -> dict[str, Any]:
    """A second direction whose query entity is the same LaunchWindow label."""
    raw["matchentities"]["candidate"].append({"label": "OrbitalDepot", "matchdirection": "express"})
    raw["matchentities"]["queryentity"].append({"label": "LaunchWindow", "matchdirection": "express"})
    raw["queryschema"]["matchdirections"].append("express")
    raw["traversal"]["steps"][0]["matchdirections"].append("express")
    return raw


async def test_a_replay_under_another_direction_sharing_the_label_is_refused() -> None:
    graph = _wire(_spec(_express_direction(_raw())), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    before = len(_history(graph))
    with pytest.raises(ValidationError, match="under match direction 'window_to_depot'"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1", fingerprint={"match_direction": "express"}))
    assert len(_history(graph)) == before
    # A same-direction replay is still accepted.
    replay = await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert replay["preference_history"]["query_entity_id"] == "window-1"


async def test_a_replay_into_a_direction_without_a_history_plan_is_refused() -> None:
    raw = _express_direction(_raw())
    raw["scoring"]["dimensions"][-1]["matchdirections"] = [DIRECTION]  # express has no preference dimension
    graph = _wire(_spec(raw), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    calls = len(graph.calls)
    with pytest.raises(ValidationError, match="under match direction 'window_to_depot'"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1", fingerprint={"match_direction": "express"}))
    assert not [c for c in graph.calls[calls:] if "MERGE (qe)" in c[0] or "AS prior" in c[0]]


async def test_a_binding_without_a_stored_label_and_no_link_evidence_is_refused() -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    # Legacy binding, and no LaunchWindow node links to the outcome: the label cannot be established.
    graph.bound["out-1"] = (None, "window-1", None)
    graph.links["out-1"] = set()
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert graph.bound["out-1"] == (None, "window-1", None)


def test_the_replay_fields_are_the_stored_identity_plus_the_direction() -> None:
    from engine import handlers

    assert (*handlers._OUTCOME_STORED_FIELDS, "match_direction") == handlers._OUTCOME_REPLAY_FIELDS


async def test_a_replay_whose_id_property_moved_is_refused() -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    # The first write resolved window-1 through LaunchWindow.window_id; a revision that
    # moved the id to another property resolves the same value to another node.
    graph.bound["out-1"] = ("LaunchWindow", "window-1", "external_id")
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert graph.bound["out-1"] == ("LaunchWindow", "window-1", "external_id")


async def test_a_labelled_binding_without_a_property_is_backfilled_from_link_evidence() -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    graph.bound["out-1"] = ("LaunchWindow", "window-1", None)
    replay = await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert replay["preference_history"]["query_entity_id"] == "window-1"
    assert graph.bound["out-1"] == ("LaunchWindow", "window-1", "window_id")


async def test_the_outcomes_own_candidate_edge_is_never_legacy_evidence() -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1", query_entity_id="depot-1"))
    # Legacy binding whose id is the candidate's: a node of the label with that id links to
    # the outcome, but it cannot be told apart from the candidate edge, so nothing is backfilled.
    graph.bound["out-1"] = (None, "depot-1", None)
    graph.links["out-1"] = {("LaunchWindow", "depot-1")}
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1", query_entity_id="depot-1"))
    assert graph.bound["out-1"] == (None, "depot-1", None)


async def test_a_candidate_carrying_the_query_label_is_never_legacy_evidence() -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    # Label stored, id property not: the only LaunchWindow node linking with the stored id
    # is the outcome's candidate (it carries the candidate id too), so nothing is backfilled.
    graph.bound["out-1"] = ("LaunchWindow", "window-1", None)
    graph.links["out-1"] = {("LaunchWindow", "window-1")}
    graph.candidate_links["out-1"] = {("LaunchWindow", "window-1")}
    with pytest.raises(ValidationError, match="already recorded for another query entity"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert graph.bound["out-1"] == ("LaunchWindow", "window-1", None)


def test_the_replay_guard_requires_exactly_one_non_candidate_query_node() -> None:
    from engine.handlers import _preference_replay_guard_cypher

    cypher = _preference_replay_guard_cypher("DockingResult", "LaunchWindow", "window_id")
    assert "MATCH (o:DockingResult {outcome_id: $outcome_id})" in cypher
    assert "OPTIONAL MATCH (qe:LaunchWindow) WHERE qe.window_id = $query_entity_id" in cypher
    assert "WITH o, collect(qe) AS matched" in cypher
    assert "size(matched) = 1" in cypher
    assert "NOT any(k IN keys(matched[0]) WHERE matched[0][k] = o.candidate_id) AS resolvable" in cypher
    assert "MERGE" not in cypher


@pytest.mark.parametrize(
    "verdict",
    [
        {"resolvable": False, "matched_count": 0},
        {"resolvable": False, "matched_count": 2},
        {"resolvable": False, "matched_count": 1},  # the one node is the outcome's candidate
    ],
)
async def test_a_replay_whose_query_entity_is_ambiguous_is_refused_before_any_history_write(
    verdict: dict[str, Any],
) -> None:
    graph = _wire(_spec(), _Graph())
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    links, calls = {k: set(v) for k, v in graph.links.items()}, len(graph.calls)
    graph.guard = verdict
    with pytest.raises(ValidationError, match="does not resolve to exactly one node"):
        await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert not [c for c in graph.calls[calls:] if "MERGE (qe)" in c[0]]
    assert graph.links == links


async def test_a_first_write_runs_no_replay_guard() -> None:
    graph = _wire(_spec(), _Graph())
    graph.guard = {"resolvable": False, "matched_count": 2}
    await handle_outcomes(TENANT, _payload(outcome_id="out-1"))
    assert not [c for c in graph.calls if "AS resolvable" in c[0]]
    assert _history(graph)
