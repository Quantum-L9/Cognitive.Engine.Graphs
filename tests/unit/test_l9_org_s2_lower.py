"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-org, ceg-domain-neutral-dogfood, s2]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD S2: the lowering is deterministic, the committed batches and manifest
are its output, and every batch honours the l9-org pack and the relationship-evidence row contract.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import validate_native_bytes
from engine.sync.generator import ASSERTION_STATUSES, MAX_RELATIONSHIP_BATCH, POLARITIES
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

SNAPSHOT = DESIGN_PACKS_ROOT / "l9-org" / "s2-snapshot"
_SPEC = importlib.util.spec_from_file_location("l9_org_s2_lower_unit", SNAPSHOT / "lower.py")
assert _SPEC is not None
assert _SPEC.loader is not None
lower = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(lower)
EDGE_KEYS = {"from_id", "to_id", "evidence_ref", "source_ref", "confidence", "assertion_status", "polarity"}


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[1:]]


def test_lowering_is_deterministic_and_matches_the_committed_fixtures() -> None:
    first, second = lower.lower(), lower.lower()
    assert lower.canonical(first) == lower.canonical(second)
    assert _jsonl(SNAPSHOT / "batches.jsonl") == first[0]
    assert _jsonl(SNAPSHOT / "manifest.jsonl") == lower.manifest_rows(*first)


def test_batches_honour_the_pack_and_the_row_contract() -> None:
    spec = validate_native_bytes((SNAPSHOT.parent / "spec.yaml").read_bytes(), "l9-org", complete=True)
    assert spec.sync is not None
    endpoints = {e.path.rsplit("/", 1)[-1]: e for e in spec.sync.endpoints}
    declared = {n.label: {p.name: p for p in n.properties} for n in spec.ontology.nodes}
    payloads, _ = lower.lower()
    node_ids: dict[str, set[str]] = {}
    for payload in payloads:
        endpoint, rows = endpoints[payload["entity_type"]], payload["batch"]
        assert 0 < len(rows) <= MAX_RELATIONSHIP_BATCH
        if endpoint.targetnode:
            props = declared[endpoint.targetnode]
            for row in rows:
                assert set(row) <= set(props), row
                assert all(row.get(p.name) is not None for p in props.values() if p.required), row
                assert row["source_class"] in ("compiled", "curated")
                assert row["record_ref"]
            node_ids.setdefault(endpoint.targetnode, set()).update(r[endpoint.idproperty] for r in rows)
            continue
        assert endpoint.fromnode is not None
        assert endpoint.tonode is not None
        for row in rows:
            assert EDGE_KEYS <= set(row) <= EDGE_KEYS | {"source_revision"}, row
            assert row["assertion_status"] in ASSERTION_STATUSES
            assert row["polarity"] in POLARITIES
            assert row["from_id"] in node_ids[endpoint.fromnode], row
            assert row["to_id"] in node_ids[endpoint.tonode], row


def test_every_fact_cites_its_source_and_no_edge_is_invented() -> None:
    extract = {r["edge_id"]: r for r in _jsonl(lower.EXTRACT / "edge-records.jsonl")}
    packet = _jsonl(lower.EXTRACT / "MANIFEST.jsonl")[0]["source_packet"]["semantic_hash"]
    for payload in lower.lower()[0]:
        for row in payload["batch"]:
            if "evidence_ref" not in row:  # a node
                if row["source_class"] == "curated":
                    assert (lower.ROOT / row["record_ref"].split("#")[0]).is_file(), row
                continue
            if row["assertion_status"] == "observed":  # compiled: an S2c edge record, bound to the packet
                record = extract[row["evidence_ref"]]
                assert row["to_id"] == record["target_id"]
                assert row["from_id"] == record["source_repository_id"].removeprefix("repo:")
                assert row["source_ref"].startswith(f"s2c:{packet}:")
            else:
                assert row["evidence_ref"].startswith("curated:")
                assert (lower.ROOT / row["source_ref"].removeprefix("curated:").split("#")[0]).is_file(), row
