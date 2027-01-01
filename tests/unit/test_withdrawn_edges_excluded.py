"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, match, withdrawal, m2-l9, withdrawn-readers]
owner: engine-team
status: active
--- /L9_META ---

WITHDRAWN-READERS (PR-A, match readers): under ``withdrawn_edges_excluded_enabled`` (which
requires ``relationship_withdrawal_enabled``) every match reader that traverses a declared edge
skips an edge marked ``_withdrawn`` (#666), in Cypher: traversal and exclusion gates, traversal
steps, the evidence mirrors (gate and step evidence refs, gate blocking nodes, dimension evidence
paths), ``preference_attention`` and the causal serializer.

Off (either flag), every query is byte-identical to before: the goldens below are the sha256 of the
canonical transcript (each query and parameter map, then the response), taken on main 2b69f9a
before the change.

Fixtures: the neutral ``match-profile`` pack (traversal step and gate, exclusion gate, dimension
evidence paths), a ``preference_attention`` variant of the synthetic ``orbital-logistics`` pack, and
a causal variant of ``match-profile`` for the serializer.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config import loader as loader_module
from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.handlers import handle_match, init_dependencies
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT

pytestmark = pytest.mark.unit

FLAG = "withdrawn_edges_excluded_enabled"
BASE = "relationship_withdrawal_enabled"
PROFILE = Path(__file__).resolve().parents[1] / "fixtures" / "match_profile" / "match-profile" / "spec.yaml"
VOLATILE = ("query_id", "execution_time_ms")
DIAGNOSTICS = (
    "match_gate_exclusion_diagnostics_enabled",
    "match_gate_blocking_nodes_enabled",
    "match_edge_evidence_refs_enabled",
    "match_dimension_evidence_edges_enabled",
)
PREDICATE = "coalesce(_wd._withdrawn, false) = false"
PATH_PREDICATE = "_wx._withdrawn"

# sha256 of the canonical transcript, on main 2b69f9a (before the change). match_profile and
# preference were re-taken for DIAG-BOUND (CTO ruling): they run with the exclusion diagnostics on,
# whose bounded query changes that one Cypher text and nothing else; RESPONSE_GOLDEN pins the rest.
GOLDEN = {
    "match_profile": "ac37d15ccde069abfc91b76aacd46a1532289b78395203364df46d0713e655ac",
    "preference": "bd45d34b6e54f5a67072c6a986e84cdaadd99c708bfc84853b6520f817c53742",
    "serializer_fixed": "b73617bad5071df6b8f9aad0612fb26cfc381856be43a086fd20fdfd0e619e12",
    "serializer_variable": "da444cbd1f6dca836fb4fc2c31e2a6f3c248ac8809c740d50f8f5f965814c669",
}
# sha256 of the response alone for the two transcripts DIAG-BOUND re-took, on main 090fa51 before it.
RESPONSE_GOLDEN = {
    "match_profile": "927afba2bf657c0a5c503ef4773e30115559ec2f6ab98aa283a4e00f2904545d",
    "preference": "e6f29d3a3e6f3dfc747e5bcc75d23c1a8c815a2946f12612feb5c3124a7ebdae",
}


class _Recorder:
    """Records each query; answers the ranking and exclusion queries with fixed rows."""

    def __init__(self, candidate: dict[str, Any]) -> None:
        self.candidate = candidate
        self.calls: list[dict[str, Any]] = []

    async def execute_query(
        self, cypher: str = "", parameters: dict[str, Any] | None = None, database: str = "", **_: Any
    ) -> list[dict[str, Any]]:
        self.calls.append({"cypher": cypher, "parameters": list((parameters or {}).items()), "database": database})
        if "AS per_row" in cypher:
            row: dict[str, Any] = {"candidate": dict(self.candidate), "failed": [1]}
            if "AS blocking" in cypher:
                row["blocking"] = [None, [{"node_id": "A1", "label": "Approval"}]]
            return [row]
        if "LIMIT $top_n" in cypher:
            return [{"candidate": dict(self.candidate), "score": 0.5}]
        return []


@pytest.fixture(autouse=True)
def _plain_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loader_module.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(loader_module.settings, "l9_env", "dev")
    for name in DIAGNOSTICS:
        monkeypatch.setattr(settings, name, True)


def _flags(monkeypatch: pytest.MonkeyPatch, *, base: bool, flag: bool) -> None:
    monkeypatch.setattr(settings, BASE, base)
    monkeypatch.setattr(settings, FLAG, flag)


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, separators=(",", ":"), default=repr).encode()).hexdigest()


def _preference_pack(root: Path) -> str:
    """The synthetic orbital pack with a preference_attention dimension and the step binding ``qe``."""
    tenant = "orbital-preference"
    raw = yaml.safe_load((SYNTHETIC_DOMAINS_ROOT / "orbital-logistics" / "spec.yaml").read_text())
    raw["domain"]["id"] = tenant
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
            "metadata": {"success_value": "success", "success_property": "outcome_type"},
        }
    )
    raw["ontology"]["edges"].append(
        {"type": "CONSIDERED", "from": "LaunchWindow", "to": "OrbitalDepot", "direction": "DIRECTED"}
        | {"category": "transaction", "managedby": "api"}
    )
    raw["traversal"] = {
        "steps": [
            {
                "name": "bind_query_window",
                "pattern": "(qe:LaunchWindow)-[:CONSIDERED]->(candidate:OrbitalDepot)",
                "required": False,
                "matchdirections": ["window_to_depot"],
            }
        ]
    }
    (root / tenant).mkdir(parents=True)
    (root / tenant / "spec.yaml").write_text(yaml.safe_dump(raw, sort_keys=False))
    return tenant


async def _profile_transcript(tmp_path: Path) -> tuple[str, _Recorder]:
    root = tmp_path / "packs"
    (root / "match-profile").mkdir(parents=True)
    shutil.copy(PROFILE, root / "match-profile" / "spec.yaml")
    driver = _Recorder({"task_id": "T1", "effort": 10.0, "record_evidence_ref": "rec:T1"})
    init_dependencies(driver, DomainPackLoader(str(root)))  # type: ignore[arg-type]
    request = {"query": {"goal_id": "G1"}, "match_direction": "ready_work", "top_n": 10}
    response = await handle_match("match-profile", request)
    stable = {k: v for k, v in response.items() if k not in VOLATILE}
    return _sha({"calls": driver.calls, "response": stable}), driver


async def _preference_transcript(tmp_path: Path) -> tuple[str, _Recorder]:
    root = tmp_path / "packs"
    tenant = _preference_pack(root)
    driver = _Recorder({"depot_id": "depot-a", "community_id": 1})
    init_dependencies(driver, DomainPackLoader(str(root)))  # type: ignore[arg-type]
    request = {"query": {"window_id": "window-1"}, "match_direction": "window_to_depot", "top_n": 10}
    response = await handle_match(tenant, request)
    stable = {k: v for k, v in response.items() if k not in VOLATILE}
    return _sha({"calls": driver.calls, "response": stable}), driver


async def _serializer_transcript(monkeypatch: pytest.MonkeyPatch, *, variable: bool) -> tuple[str, _Recorder]:
    from engine.causal.serializer import CausalSubgraphSerializer
    from engine.config.schema import DomainSpec

    monkeypatch.setattr(settings, "causal_serializer_variable_depth", variable)
    raw = yaml.safe_load(PROFILE.read_text())
    raw["causal"] = {"enabled": True, "causal_edges": [{"edge_type": "SERVES", "source_label": "Task"}]}
    raw["causal"]["causal_edges"][0]["target_label"] = "Goal"
    driver = _Recorder({})
    serializer = CausalSubgraphSerializer(driver, DomainSpec.model_validate(raw))  # type: ignore[arg-type]
    result = await serializer.serialize_neighborhood("T1", "Task", max_depth=2, id_property="task_id")
    return _sha({"calls": driver.calls, "response": result}), driver


async def _transcript(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, _Recorder]:
    if name == "match_profile":
        return await _profile_transcript(tmp_path)
    if name == "preference":
        return await _preference_transcript(tmp_path)
    return await _serializer_transcript(monkeypatch, variable=name == "serializer_variable")


def _cypher(driver: _Recorder) -> str:
    return "\n".join(call["cypher"] for call in driver.calls)


@pytest.mark.parametrize("name", sorted(GOLDEN))
@pytest.mark.parametrize(("base", "flag"), [(False, False), (True, False), (False, True)])
async def test_off_is_byte_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, base: bool, flag: bool
) -> None:
    """Either flag off: no reader changes (the new flag alone is inert without the withdrawal contract)."""
    _flags(monkeypatch, base=base, flag=flag)
    digest, driver = await _transcript(name, tmp_path, monkeypatch)
    assert "_withdrawn" not in _cypher(driver)
    assert digest == GOLDEN[name]


@pytest.mark.parametrize("name", sorted(RESPONSE_GOLDEN))
@pytest.mark.parametrize(("base", "flag"), [(False, False), (True, False), (False, True)])
async def test_off_response_is_byte_identical_to_main_before_diag_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, base: bool, flag: bool
) -> None:
    _flags(monkeypatch, base=base, flag=flag)
    module = sys.modules[__name__]
    captured: list[Any] = []

    def _capture(value: Any) -> str:
        captured.append(value)
        return ""

    monkeypatch.setattr(module, "_sha", _capture)
    await _transcript(name, tmp_path, monkeypatch)
    response_sha = hashlib.sha256(
        json.dumps(captured[0]["response"], separators=(",", ":"), default=repr).encode()
    ).hexdigest()
    assert response_sha == RESPONSE_GOLDEN[name]


LIVE_PATH = "all(_wx IN relationships({var}) WHERE coalesce(_wx._withdrawn, false) = false)"


async def test_on_filters_every_match_reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _flags(monkeypatch, base=True, flag=True)
    _, driver = await _profile_transcript(tmp_path)
    cypher = _cypher(driver)
    expected = {
        "traversal gate": "EXISTS { MATCH (candidate)-[_wd:SERVES]->(t:Goal) WHERE t.goal_id = $goal_id AND "
        + PREDICATE
        + " }",
        "exclusion gate": "NOT EXISTS { MATCH (candidate)-[_wd:NEEDS_APPROVAL]->(excluded) WHERE excluded.granted = "
        "$gate_approvals_granted_value AND " + PREDICATE + " }",
        "traversal step": "MATCH _tp0 = (candidate:Task)-[:SERVES]->(goal:Goal) WHERE " + LIVE_PATH.format(var="_tp0"),
        "step evidence refs": "MATCH ev_p0 = (candidate:Task)-[:SERVES]->(goal:Goal) WHERE "
        + LIVE_PATH.format(var="ev_p0"),
        "gate evidence refs": "MATCH (candidate)-[rel:SERVES]->(t:Goal) WHERE t.goal_id = $goal_id AND "
        "coalesce(rel._withdrawn, false) = false RETURN rel.evidence_ref AS ref",
        "dimension evidence paths": "MATCH p = (candidate)-[:USES]->(n0:Resource) WHERE " + LIVE_PATH.format(var="p"),
        "blocking nodes": "COLLECT { MATCH (candidate)-[_wd:NEEDS_APPROVAL]->(excluded) WHERE excluded.granted = "
        "$gate_approvals_granted_value AND " + PREDICATE + " WITH DISTINCT",
    }
    missing = [reader for reader, fragment in expected.items() if fragment not in cypher]
    assert missing == []


async def test_on_filters_preference_attention_before_its_sample_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _flags(monkeypatch, base=True, flag=True)
    _, driver = await _preference_transcript(tmp_path)
    cypher = _cypher(driver)
    sample = cypher[cypher.index("COLLECT { MATCH (qe)-[_wd:") :]
    sample = sample[: sample.index("LIMIT $pref_sample_k_launch_preference")]
    assert "= $pref_success_launch_preference AND " + PREDICATE in sample  # before the LIMIT
    assert "OPTIONAL MATCH _tp0 = (qe:LaunchWindow)-[:CONSIDERED]->(candidate:OrbitalDepot) WHERE " in cypher


@pytest.mark.parametrize("variable", [False, True])
async def test_on_filters_the_causal_serializer_before_its_node_cap(
    monkeypatch: pytest.MonkeyPatch, variable: bool
) -> None:
    _flags(monkeypatch, base=True, flag=True)
    _, driver = await _serializer_transcript(monkeypatch, variable=variable)
    inner = _cypher(driver).split("CALL {", 1)[1].split("}", 1)[0]
    assert "WHERE depth <= $max_depth AND " + LIVE_PATH.format(var="path") in inner
    assert inner.index(LIVE_PATH.format(var="path")) < inner.index("LIMIT $max_nodes")


async def test_on_without_row_scope_still_separates_steps_from_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the RU-011 rollback each step's WHERE would swallow the gates; ``WITH *`` keeps them apart."""
    _flags(monkeypatch, base=True, flag=True)
    monkeypatch.setattr(settings, "gate_where_row_scope", False)
    _, driver = await _profile_transcript(tmp_path)
    ranking = next(call["cypher"] for call in driver.calls if "LIMIT $top_n" in call["cypher"])
    step_end = ranking.index(LIVE_PATH.format(var="_tp0")) + len(LIVE_PATH.format(var="_tp0"))
    assert ranking[step_end:].lstrip().startswith("WITH *")


def test_the_flag_requires_the_withdrawal_contract() -> None:
    from engine.config.settings import Settings

    with pytest.raises(ValueError, match="requires relationship_withdrawal_enabled"):
        Settings(withdrawn_edges_excluded_enabled=True, relationship_withdrawal_enabled=False)
    assert Settings(withdrawn_edges_excluded_enabled=True, relationship_withdrawal_enabled=True)


DOMAIN = {"match_profile": "match-profile", "preference": "orbital-preference"}
OWN = {BASE.upper(): True, FLAG.upper(): True}


@pytest.mark.parametrize("name", sorted(GOLDEN))
async def test_a_domains_own_values_reach_its_readers_and_no_other_domains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """DOMAIN-SETTINGS: on for the domain is the process-wide on; on for another domain is off."""
    _flags(monkeypatch, base=False, flag=False)
    monkeypatch.setattr(settings, "domain_setting_overrides", {"another-domain": OWN})
    beside, _ = await _transcript(name, tmp_path / "beside", monkeypatch)
    assert beside == GOLDEN[name]
    monkeypatch.setattr(settings, "domain_setting_overrides", {DOMAIN.get(name, "match-profile"): OWN})
    own, _ = await _transcript(name, tmp_path / "own", monkeypatch)
    monkeypatch.setattr(settings, "domain_setting_overrides", {})
    _flags(monkeypatch, base=True, flag=True)
    process, _ = await _transcript(name, tmp_path / "process", monkeypatch)
    assert own == process != GOLDEN[name]
