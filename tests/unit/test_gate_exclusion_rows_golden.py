"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, match, gate-exclusion, refactor, golden]
owner: engine-team
status: active
--- /L9_META ---

SONAR-GATEROWS: ``_gate_exclusion_rows`` (AG-04R GAP-3) is refactored for cognitive complexity
with no behaviour change. This golden pins, for each combination of the GATEDIAG
(``match_gate_blocking_nodes_enabled``) and GR-EVREF (``match_edge_evidence_refs_enabled``)
flags, every Cypher text and parameter map ``handle_match`` sends (parameter order included) and
the normalized response, as the code produced them before the refactor.

Fixture: the l9-org design pack (read only) served from a temporary root, in ``executable_now``,
whose exclusion gate ``required_decisions_decided`` can name blocking nodes. The graph driver is a
fake that records every query and returns fixed rows: two ranked candidates and two excluded
ones, one with blocking nodes beyond the cap and one without.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from engine.config import loader as loader_module
from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.handlers import handle_match, init_dependencies
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

TENANT = "l9-org"
GATEDIAG = "match_gate_blocking_nodes_enabled"
EVREF = "match_edge_evidence_refs_enabled"
VOLATILE = ("query_id", "execution_time_ms")

# sha256 of the canonical JSON transcript (every query and parameter map, then the response).
# Taken on main d1a08fb before the refactor; re-taken for DIAG-BOUND (CTO ruling), whose bounded
# diagnostic query changes the Cypher text of these configurations (all run with the diagnostics
# on) and nothing else: parameter maps and the response are unchanged, as RESPONSE_GOLDEN pins.
GOLDEN = {
    (False, False): "69aaa9b06b3ba7d2441731ff4f7c903eed5308cfe4fd59630733cc3e0933809e",
    (False, True): "243d81831aa47a71b40149548cf8e63c5e73b104820a05e0d8cf1a139b386c21",
    (True, False): "d02e2ff745bafb74b34a72b968be0c64ebf9276311cf2e021fee15aba9c0bf2b",
    (True, True): "196875218f368959830b58f486b9d3da706df97704de4e999d71712b193ff742",
}
# sha256 of the canonical JSON response alone, taken on main 91ac5024 before DIAG-BOUND: the
# response is the invariant a query restructure must keep byte-for-byte.
RESPONSE_GOLDEN = {
    (False, False): "0392ef79e123e1ad8a5ad817caca4cf2ed64b77509bb5e1686f693550d7d4ff5",
    (False, True): "b41a45ef5abfe5ae0d82ad4c7085053adf383653612edf8233535b2b48f48a76",
    (True, False): "0b818622d7d90e65af14fac4974e375a1bf42446731fe0c157648acf2660ef03",
    (True, True): "db0e51fcdb36c1512e77046c28c65c1e2f930ac2c78ed8109f09fea85f404893",
}


class _RecordingDriver:
    """Records each query; answers the ranking and exclusion queries with fixed rows."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        self.calls.append({"cypher": cypher, "parameters": list(parameters.items()), "database": database})
        if "AS per_row" in cypher:
            return self._excluded(blocking="AS blocking" in cypher)
        if "LIMIT $top_n" in cypher:
            return self._ranked(summary="evidence_ref_summary" in cypher)
        return []

    @staticmethod
    def _ranked(*, summary: bool) -> list[dict[str, Any]]:
        rows = []
        for cid, score in (("C0", 0.25), ("C2", 0.1667)):
            row: dict[str, Any] = {
                "candidate": {"intervention_id": cid, "objective_id": "OBJ-1", "record_ref": f"curated:{cid}"},
                "score": score,
                "dimension_scores": {"downstream_reach": score, "readiness": 0.0, "effort_efficiency": 0.0},
                "dimension_known": {"downstream_reach": True, "readiness": False, "effort_efficiency": False},
                "absent_sources": [],
            }
            if summary:
                row["evidence_ref_summary"] = {"refs": [f"curated:ADVANCES:{cid}->OBJ-1"], "dropped": 0}
            rows.append(row)
        return rows

    @staticmethod
    def _excluded(*, blocking: bool) -> list[dict[str, Any]]:
        many = [{"node_id": f"DQ-{n}", "label": "Decision"} for n in range(12)]
        first: dict[str, Any] = {
            "candidate": {"intervention_id": "C1", "entity_ref": "intervention:C1", "objective_id": "OBJ-1"},
            "failed": [2],
        }
        second: dict[str, Any] = {"candidate": {"intervention_id": "C3", "objective_id": "OBJ-1"}, "failed": [0, 2]}
        if blocking:
            first["blocking"] = [None, None, many]
            second["blocking"] = [None, None, None]
        return [first, second]


@pytest.fixture(autouse=True)
def _plain_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loader_module.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(loader_module.settings, "l9_env", "dev")


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=False, separators=(",", ":"), ensure_ascii=False, default=repr).encode()


async def _transcript(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, gatediag: bool, evref: bool) -> bytes:
    monkeypatch.setattr(settings, "match_gate_exclusion_diagnostics_enabled", True)
    monkeypatch.setattr(settings, GATEDIAG, gatediag)
    monkeypatch.setattr(settings, EVREF, evref)
    root = tmp_path / "packs"
    (root / TENANT).mkdir(parents=True)
    shutil.copy(DESIGN_PACKS_ROOT / TENANT / "spec.yaml", root / TENANT / "spec.yaml")
    driver = _RecordingDriver()
    init_dependencies(driver, DomainPackLoader(str(root)))  # type: ignore[arg-type]
    request = {"query": {"objective_id": "OBJ-1"}, "match_direction": "executable_now", "top_n": 10}
    response = await handle_match(TENANT, request)
    stable = {k: v for k, v in response.items() if k not in VOLATILE}
    assert any("AS per_row" in call["cypher"] for call in driver.calls), "the exclusion query must run"
    return _canonical({"calls": driver.calls, "response": stable})


@pytest.mark.parametrize(("gatediag", "evref"), sorted(GOLDEN))
async def test_gate_exclusion_rows_are_byte_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gatediag: bool, evref: bool
) -> None:
    transcript = await _transcript(tmp_path, monkeypatch, gatediag=gatediag, evref=evref)
    assert hashlib.sha256(transcript).hexdigest() == GOLDEN[(gatediag, evref)]


@pytest.mark.parametrize(("gatediag", "evref"), sorted(RESPONSE_GOLDEN))
async def test_the_response_is_byte_identical_to_main_before_diag_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gatediag: bool, evref: bool
) -> None:
    transcript = json.loads(await _transcript(tmp_path, monkeypatch, gatediag=gatediag, evref=evref))
    assert hashlib.sha256(_canonical(transcript["response"])).hexdigest() == RESPONSE_GOLDEN[(gatediag, evref)]


async def test_fixture_exercises_blocking_nodes_and_their_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Guard against a vacuous golden: the blocking path, its cap and the no-blocking row all run."""
    transcript = json.loads(await _transcript(tmp_path, monkeypatch, gatediag=True, evref=True))
    excluded = [c for c in transcript["response"]["candidates"] if c["eligible"] is False]
    assert [c["candidate"]["intervention_id"] for c in excluded] == ["C1", "C3"]
    c1_gate = next(g for g in excluded[0]["failed_gates"] if g["gate_id"] == "required_decisions_decided")
    assert c1_gate["blocking_nodes_truncated"] is True
    assert len(c1_gate["blocking_nodes"]) == settings.match_gate_blocking_nodes_limit
    c3_gates = {g["gate_id"]: g for g in excluded[1]["failed_gates"]}
    assert "blocking_nodes" not in c3_gates["advances_objective"]  # a traversal failure has no node
    assert c3_gates["required_decisions_decided"]["blocking_nodes"] == []
