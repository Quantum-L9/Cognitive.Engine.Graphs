"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, config, tenancy, domain-settings]
owner: engine-team
status: active
--- /L9_META ---

DOMAIN-SETTINGS: one domain runs with its own values for a closed list of settings and every
other domain keeps the process values. The readers of the withdrawn-edge filter are covered one by
one, per domain, in ``test_withdrawn_edges_excluded.py`` and ``test_withdrawn_edges_excluded_gds.py``.

``PLASTICOS_STATEMENTS`` is the sha256 of every statement the PlasticOS pack compiles to (a match in
each direction with every diagnostic on, each node sync, each graph job, resolution), taken by running
``_plasticos_statements`` on the tree of tag v2.9.0, which has no domain settings.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import types
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from engine.config import loader as loader_module
from engine.config.loader import DomainPackLoader
from engine.config.schema import DomainSpec, SemanticRegistrySpec
from engine.config.settings import Settings, settings
from engine.sync.generator import SyncGenerator

pytestmark = pytest.mark.unit

PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "design_packs"
WITHDRAWAL, EXCLUDED = "RELATIONSHIP_WITHDRAWAL_ENABLED", "WITHDRAWN_EDGES_EXCLUDED_ENABLED"
MARKER = "SYNC_LINE_PROVENANCE_MARKER_ENABLED"
STALE, FACTS = "SYNC_STALE_ROW_GUARD_ENABLED", "MATCH_FACT_STATUS_ENABLED"
ALL_ON = {WITHDRAWAL: True, EXCLUDED: True, STALE: True, FACTS: True}
PLASTICOS_STATEMENTS = "a2d7263f7a309f858ee2e3b88192ac3143d73142064f2cd3d7c0a12807b10752"


# ── Refusals at start ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ('{"l9-ops": {"GDS_ENABLED": true}}', "'GDS_ENABLED' cannot be set per domain"),
        ('{"l9-ops": {"relationship_withdrawal_enabled": true}}', "cannot be set per domain"),
        ('{"l9-ops": {"RELATIONSHIP_WITHDRAWAL_ENABLED": "true"}}', "must be true or false"),
        ('{"l9-ops": {"RELATIONSHIP_WITHDRAWAL_ENABLED": 1}}', "must be true or false"),
        ('{"l9-ops": {"RELATIONSHIP_WITHDRAWAL_ENABLED": null}}', "must be true or false"),
        ('{"l9-ops": {}}', "non-empty object"),
        ('{"l9-ops": true}', "non-empty object"),
        ('{" ": {"MATCH_FACT_STATUS_ENABLED": true}}', "blank or padded"),
        ('{"l9-ops ": {"MATCH_FACT_STATUS_ENABLED": true}}', "blank or padded"),
        ('["l9-ops"]', "must be a JSON object"),
        (
            '{"l9-ops": {"MATCH_FACT_STATUS_ENABLED": true}, "l9-ops": {"RELATIONSHIP_WITHDRAWAL_ENABLED": true}}',
            "Duplicate JSON key: l9-ops",
        ),
        (
            '{"l9-ops": {"MATCH_FACT_STATUS_ENABLED": true, "MATCH_FACT_STATUS_ENABLED": false}}',
            "Duplicate JSON key: MATCH_FACT_STATUS_ENABLED",
        ),
        ('{"l9-ops": {"WITHDRAWN_EDGES_EXCLUDED_ENABLED": true}}', "l9-ops: WITHDRAWN_EDGES_EXCLUDED_ENABLED requires"),
    ],
)
def test_anything_else_in_the_setting_stops_the_start(monkeypatch: pytest.MonkeyPatch, raw: str, reason: str) -> None:
    monkeypatch.setenv("DOMAIN_SETTING_OVERRIDES", raw)
    with pytest.raises(ValidationError, match=reason):
        Settings()


def test_text_that_is_not_json_stops_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOMAIN_SETTING_OVERRIDES", "l9-ops=on")
    with pytest.raises(ValidationError, match="domain_setting_overrides"):
        Settings()


def test_dependencies_hold_for_the_domain_not_for_the_process() -> None:
    both = {"l9-ops": {WITHDRAWAL: True, EXCLUDED: True}}
    assert Settings(domain_setting_overrides=both)
    # the process value can supply what the domain's own value needs ...
    assert Settings(relationship_withdrawal_enabled=True, domain_setting_overrides={"l9-ops": {EXCLUDED: True}})
    # ... and a domain can switch it off under a process value that needs it
    with pytest.raises(ValidationError, match="l9-ops: WITHDRAWN_EDGES_EXCLUDED_ENABLED requires"):
        Settings(
            relationship_withdrawal_enabled=True,
            withdrawn_edges_excluded_enabled=True,
            domain_setting_overrides={"l9-ops": {WITHDRAWAL: False}},
        )
    with pytest.raises(ValidationError, match="l9-ops: SYNC_STALE_ROW_GUARD_ENABLED requires"):
        Settings(sync_declared_projection_enabled=False, domain_setting_overrides={"l9-ops": {STALE: True}})


def test_a_domain_without_a_pack_directory_stops_the_boot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.boot import DomainSettingOverridesError, GraphLifecycle

    (tmp_path / "l9-ops").mkdir()  # there, but no admitted pack: the process still serves the others
    loader = DomainPackLoader(str(tmp_path))
    monkeypatch.setattr(settings, "domain_setting_overrides", {"l9-ops": ALL_ON})
    GraphLifecycle._check_domain_setting_overrides(loader)
    monkeypatch.setattr(settings, "domain_setting_overrides", {"l9_ops": ALL_ON})
    with pytest.raises(DomainSettingOverridesError, match="l9_ops"):
        GraphLifecycle._check_domain_setting_overrides(loader)


# ── The one reader function ──────────────────────────────────────────────────


@pytest.mark.parametrize("name", sorted({*ALL_ON, MARKER}))
def test_each_setting_has_the_domains_own_value_else_the_process_value(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    from engine.config.domain_settings import domain_setting

    monkeypatch.setattr(settings, "domain_setting_overrides", {"on": {name: True}, "off": {name: False}})
    for process in (False, True):
        monkeypatch.setattr(settings, name.lower(), process)
        assert domain_setting(name, "on") is True  # type: ignore[arg-type]
        assert domain_setting(name, "off") is False  # type: ignore[arg-type]
        assert domain_setting(name, "another") is process  # type: ignore[arg-type]
    for other in set(ALL_ON) - {name}:  # a domain's map says nothing about the settings it does not name
        assert domain_setting(other, "on") is getattr(settings, other.lower())  # type: ignore[arg-type]


@pytest.mark.parametrize("domain_id", [None, "", 0])
def test_a_caller_without_a_domain_fails(domain_id: Any) -> None:
    from engine.config.domain_settings import domain_setting
    from engine.utils.withdrawn_edges import withdrawn_edges_excluded

    with pytest.raises(TypeError, match="without a domain id"):
        domain_setting(WITHDRAWAL, domain_id)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="without a domain id"):
        withdrawn_edges_excluded(domain_id)
    for asked in (domain_setting, withdrawn_edges_excluded):  # leaving the domain out is a TypeError too
        assert inspect.signature(asked).parameters["domain_id"].default is inspect.Parameter.empty


def test_only_the_closed_list_can_be_asked() -> None:
    from engine.config.domain_settings import domain_setting

    with pytest.raises(ValueError, match="not a domain-scoped setting"):
        domain_setting("GDS_ENABLED", "l9-ops")  # type: ignore[arg-type]


# ── The readers outside the withdrawn-edge filter ────────────────────────────


def _l9_ops(domain_id: str, *, guard: bool = False) -> DomainSpec:
    raw = yaml.safe_load((PACKS / "l9-ops" / "spec.yaml").read_text())
    raw["domain"]["id"] = domain_id
    for endpoint in raw["sync"]["endpoints"]:
        endpoint.pop("staleguard", None)
    if guard:
        raw["sync"]["endpoints"][0]["staleguard"] = True
    return DomainSpec(**raw)


def test_the_stale_row_guard_is_on_for_the_named_domain_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "domain_setting_overrides", {"named": {STALE: True}})

    def statement(domain_id: str) -> str:
        spec = _l9_ops(domain_id, guard=True)
        return SyncGenerator(spec).generate_sync_query(spec.sync.endpoints[0], [])

    assert "stale_write" in statement("named")
    assert "stale_write" not in statement("other")


def test_fact_status_is_on_for_the_named_domain_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.gates.compiler import GateCompiler
    from engine.handlers import _fact_plan, _subgraph_fact_plans

    monkeypatch.setattr(settings, "domain_setting_overrides", {"named": ALL_ON, "facts-only": {FACTS: True}})
    seen = {}
    for domain_id in ("named", "facts-only", "other"):
        spec = _l9_ops(domain_id)
        assert spec.factstatus, "the fixture pack declares facts"
        plan = _fact_plan(spec, GateCompiler(spec), "capability_providers", "Repository")
        seen[domain_id] = (plan.live_only if plan else None, len(_subgraph_fact_plans(spec)) > 0)
    assert seen == {"named": (True, True), "facts-only": (False, True), "other": (None, False)}


async def test_withdrawal_rows_are_read_for_the_named_domain_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine import handlers

    async def versioned(*_: Any, **__: Any) -> dict[str, Any]:
        return {"path": "versioned"}

    monkeypatch.setattr(handlers, "_sync_relationships_versioned", versioned)
    monkeypatch.setattr(settings, "domain_setting_overrides", {"named": {WITHDRAWAL: True}})
    batch = [{"from_id": "a", "to_id": "b", "evidence_ref": "t:1", "op": "withdraw", "evidence_version": 2}]

    async def sync(domain_id: str) -> dict[str, Any]:
        spec = _l9_ops(domain_id)
        endpoint = next(e for e in spec.sync.endpoints if e.targetedge)
        return await handlers._sync_relationships(
            types.SimpleNamespace(),  # type: ignore[arg-type]
            spec,
            endpoint,
            entity_type="provides",
            batch=batch,
            tenant=domain_id,
        )

    assert await sync("named") == {"path": "versioned"}
    with pytest.raises(handlers.ValidationError):  # the new keys stay unknown keys
        await sync("other")


async def test_evidence_scoring_honours_withdrawal_for_the_named_domain_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.scoring import graph_evidence

    honoured: list[bool] = []

    def classify(*_: Any, honour_withdrawal: bool, **__: Any) -> tuple[list[Any], list[Any]]:
        honoured.append(honour_withdrawal)
        return [], []

    class Driver:
        def get_driver(self) -> None:
            return None

        async def execute_read(self, *_: Any, **__: Any) -> list[Any]:
            return []

    monkeypatch.setattr(graph_evidence, "_classify_evidence_rows", classify)
    monkeypatch.setattr(settings, "domain_setting_overrides", {"named": {WITHDRAWAL: True}})
    binding = graph_evidence.GraphEvidenceBinding(Driver(), {})  # type: ignore[arg-type]
    for domain_id in ("named", "other"):
        await binding.read(database=domain_id, entity_refs=["cave:1"])
    assert honoured == [True, False]


async def test_training_reads_skip_withdrawn_edges_for_the_named_domain_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.kge.lifecycle import extract_graph_triples

    monkeypatch.setattr(settings, "domain_setting_overrides", {"named": ALL_ON})
    seen: dict[str, str] = {}

    class Driver:
        async def execute_read(self, cypher: str, **kwargs: Any) -> list[Any]:
            seen[kwargs["database"]] = seen.get(kwargs["database"], "") + cypher
            return []

    for domain_id in ("named", "other"):
        await extract_graph_triples(Driver(), domain_id, domain_id, _l9_ops(domain_id))  # type: ignore[arg-type]
    assert "_withdrawn" in seen["named"]
    assert "_withdrawn" not in seen["other"]
    assert seen["named"].replace("AND coalesce(r._withdrawn, false) = false ", "") == seen["other"]


# ── PlasticOS beside an l9-ops that has all four on ──────────────────────────


class _Zero(dict):  # type: ignore[type-arg]
    def __missing__(self, key: str) -> int:
        return 0


class _Recorder:
    """Records each statement; one row that answers any column lets every reader reach its last query."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute_query(self, cypher: str = "", *_: Any, **__: Any) -> list[dict[str, Any]]:
        self.statements.append(cypher)
        if "LIMIT $top_n" in cypher or "AS per_row" in cypher:
            return [
                {"candidate": {"facility_id": "f1", "opportunity_id": "o1"}, "score": 0.5, "failed": [], "blocking": []}
            ]
        return [_Zero()]

    execute_write = execute_read = execute_query


async def _plasticos_statements(monkeypatch: pytest.MonkeyPatch, domain_id: str = "plasticos") -> list[str]:
    """Every statement the PlasticOS pack compiles to; runs unchanged on the v2.9.0 tree."""
    from engine.gds.scheduler import GDSScheduler
    from engine.handlers import handle_match, init_dependencies
    from engine.resolution.resolver import EntityResolver
    from engine.resolution.similarity import SimilarityScorer

    monkeypatch.setattr(loader_module.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(loader_module.settings, "l9_env", "dev")
    for name in ("gate_exclusion_diagnostics", "gate_blocking_nodes", "edge_evidence_refs", "dimension_evidence_edges"):
        monkeypatch.setattr(settings, f"match_{name}_enabled", True)
    monkeypatch.setattr(settings, "gds_node_similarity_enabled", True)
    driver, loader = _Recorder(), DomainPackLoader(str(PACKS))
    init_dependencies(driver, loader)  # type: ignore[arg-type]
    spec = loader.load_domain(domain_id)
    query = {"polymer_type": "HDPE", "form": "REGRIND", "mfi": 4.5, "density": 0.95, "contamination_pct": 3.0}
    query |= {"lat": 35.0, "lon": -90.0, "target_price": 400.0, "community_id": 1, "volume_tons": 10.0}
    for direction in spec.queryschema.matchdirections:
        await handle_match(domain_id, {"query": query, "match_direction": direction, "top_n": 10})
    assert spec.sync is not None
    for endpoint in spec.sync.endpoints:
        if not endpoint.targetedge:
            driver.statements.append(SyncGenerator(spec).generate_sync_query(endpoint, []))
    scheduler = GDSScheduler(spec, driver)  # type: ignore[arg-type]
    for job in spec.gdsjobs:
        await scheduler._run_algorithm(job)
    registry = SemanticRegistrySpec(enabled=True)
    await EntityResolver(registry, driver, domain_id, spec)._find_canonical(["a", "b"], "Facility")  # type: ignore[arg-type]
    await SimilarityScorer(registry, driver, domain_id, spec)._structural_similarity("a", "b", "Facility")  # type: ignore[arg-type]
    return driver.statements


def _digest(statements: list[str]) -> str:
    return hashlib.sha256(json.dumps(statements).encode()).hexdigest()


async def test_plasticos_statements_are_those_of_v2_9_0_beside_an_l9_ops_with_all_four_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "domain_setting_overrides", {"l9-ops": ALL_ON})
    statements = await _plasticos_statements(monkeypatch)
    assert len(statements) > 15
    assert _digest(statements) == PLASTICOS_STATEMENTS


async def test_the_plasticos_digest_sees_a_domain_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    """The control: the same settings on PlasticOS itself change the digest, so the test above can fail."""
    monkeypatch.setattr(settings, "domain_setting_overrides", {"plasticos": ALL_ON})
    assert _digest(await _plasticos_statements(monkeypatch)) != PLASTICOS_STATEMENTS
