"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-org, ceg-domain-neutral-dogfood, s3]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD S3: fast counterparts of the real-Neo4j witnesses
(tests/integration/test_l9_org_s3_evaluation.py). Each variant differs from the frozen S2 snapshot
by exactly its named change; W2's fact is outside every gate, traversal step and scoring expression
of the l9-org pack; the reproduction record binds the committed snapshot and flags.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

_SPEC = importlib.util.spec_from_file_location(
    "l9_org_s3_witness_unit", DESIGN_PACKS_ROOT / "l9-org" / "s3-witnesses" / "witness.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
w = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(w)
RECORD = Path(__file__).resolve().parents[2] / (
    "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S3/REPRODUCTION.json"
)


def _facts(payloads: list[dict[str, Any]]) -> Counter[bytes]:
    return Counter(w.canonical({"t": p["entity_type"], "row": row}) for p in payloads for row in p["batch"])


def _diff(name: str) -> tuple[list[Any], list[Any]]:
    base, other = _facts(w.variant("base")), _facts(w.variant(name))
    removed = [json.loads(k) for k in (base - other).elements()]
    added = [json.loads(k) for k in (other - base).elements()]
    return removed, added


def test_base_is_the_frozen_snapshot() -> None:
    lines = (w.SNAPSHOT / "batches.jsonl").read_text(encoding="utf-8").splitlines()[1:]
    assert w.variant("base") == [json.loads(line) for line in lines]


def test_w1_changes_only_dq3_decided() -> None:
    removed, added = _diff("w1")
    assert [r["row"]["decision_id"] for r in removed] == ["DQ-3"]
    assert [a["row"] for a in added] == [{**removed[0]["row"], "decided": True}]


def test_w2_changes_one_repository_fact_that_no_gate_traversal_or_score_reaches() -> None:
    removed, added = _diff("w2")
    assert [r["row"]["repository_id"] for r in removed] == [w.W2_REPOSITORY]
    assert [a["row"] for a in added] == [{**removed[0]["row"], "revision": "git:w2-irrelevant"}]
    raw = yaml.safe_load((w.PACK / "spec.yaml").read_text(encoding="utf-8"))
    reasoning = json.dumps([raw["gates"], raw["traversal"], raw["scoring"], raw["matchentities"]])
    assert "Repository" not in reasoning
    assert "repository_id" not in reasoning
    for edge in raw["ontology"]["edges"]:  # the only Repository edges are outside every gate and pattern
        if "Repository" in (edge["from"], edge["to"]):
            assert edge["type"] not in reasoning, edge


def test_w3_adds_only_controlled_dependency_edges_onto_c1s_capability() -> None:
    removed, added = _diff("w3")
    assert removed == []
    assert {a["t"] for a in added} == {"depends-on"}
    assert {a["row"]["to_id"] for a in added} == {w.W3_UPSTREAM}
    assert all(a["row"]["evidence_ref"].startswith("controlled:") for a in added)
    capabilities = {r["capability_id"] for p in w.base() if p["entity_type"] == "capabilities" for r in p["batch"]}
    assert {a["row"]["from_id"] for a in added} <= capabilities


def test_w6_keeps_every_fact_and_changes_only_insertion_order() -> None:
    assert _diff("w6") == ([], [])
    assert w.variant("w6") != w.base()


def test_w7_removes_only_reach_edges() -> None:
    removed, added = _diff("w7")
    assert added == []
    assert {r["t"] for r in removed} <= {"resolves", "delivers"}


def test_reproduction_record_binds_the_committed_snapshot_and_flags() -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    # The snapshot was redacted on 2026-12-30: the record names the original, REDACTION.md binds both files.
    redaction = (RECORD.parents[2] / "REDACTION.md").read_text(encoding="utf-8")
    for key, name in (("snapshot_manifest_sha256", "manifest.jsonl"), ("snapshot_batches_sha256", "batches.jsonl")):
        original = record[key].removeprefix("sha256:")
        here = hashlib.sha256((w.SNAPSHOT / name).read_bytes()).hexdigest()
        row = f"| `tests/fixtures/design_packs/l9-org/s2-snapshot/{name}` | `{original}` | `{here}` |"
        assert redaction.count(row) == 1, key
    assert record["pack_spec_sha256"] == "sha256:" + hashlib.sha256((w.PACK / "spec.yaml").read_bytes()).hexdigest()
    assert record["served_revision"]["sha256"] == record["pack_spec_sha256"].removeprefix("sha256:")
    assert record["flags"] == dict.fromkeys(w.FLAGS, True)
    assert sorted(record["requests"]) == sorted(w.DIRECTIONS)
    assert record["identity_excludes"] == list(w.VOLATILE)
    spec = yaml.safe_load((w.PACK / "spec.yaml").read_text(encoding="utf-8"))
    defaults = {d["weightkey"]: d["defaultweight"] for d in spec["scoring"]["dimensions"]}
    assert record["effective_weights"] == defaults  # no request override (GAP-4: weights_used is {})
