"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-org-r, ceg-domain-neutral-dogfood, s2r]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD S2R (S4R-PREREG repairs R2 and R3): the re-lowering is current, differs
from the frozen S2 lowering only by the record-sourced ``reach_modelled`` facts (R2) and the
record-sourced ``ADVANCES`` relationship evidence (R3, S2R-ADVANCES), cites a record heading that
exists for every value, gives every lowered edge a namespaced ``evidence_ref``, and the ``l9-org-r``
pack differs from the frozen ``l9-org`` pack only where R2 and R3 need it. The frozen S2 snapshot and S1 pack stay byte-for-byte what the S3/S4 records bind.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config.loader import validate_native_bytes
from engine.models.payloads import ENTITY_REF_PATTERN
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
S2R = REPO / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2R"
S2 = DESIGN_PACKS_ROOT / "l9-org" / "s2-snapshot"
FROZEN_SPEC = DESIGN_PACKS_ROOT / "l9-org" / "spec.yaml"
REVISION_SPEC = DESIGN_PACKS_ROOT / "l9-org-r" / "spec.yaml"
S3_RECORD = REPO / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S3/REPRODUCTION.json"

_SPEC = importlib.util.spec_from_file_location("l9_org_s2r_lower_unit", S2R / "lower.py")
assert _SPEC is not None
assert _SPEC.loader is not None
lower = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(lower)


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[1:]]


def _interventions(payloads: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["intervention_id"]: r for p in payloads if p["entity_type"] == "interventions" for r in p["batch"]}


def _anchor(heading: str) -> str:
    """GitHub heading anchor: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def test_batches_and_manifest_are_current() -> None:
    payloads, skipped = lower.lower()
    assert _jsonl(S2R / "batches.jsonl") == payloads, "rerun lanes/S2R/lower.py"
    assert _jsonl(S2R / "manifest.jsonl") == json.loads(json.dumps(lower.manifest_rows(payloads, skipped)))


def test_s2r_differs_from_s2_only_by_reach_modelled_and_advances_facts() -> None:
    s2, s2r = _jsonl(S2 / "batches.jsonl"), _jsonl(S2R / "batches.jsonl")
    assert [p["entity_type"] for p in s2r] == [*(p["entity_type"] for p in s2), "advances"]
    for before, after in zip(s2, s2r[: len(s2)], strict=True):
        if before["entity_type"] != "interventions":
            assert after == before, before["entity_type"]
    old, new = _interventions(s2), _interventions(s2r)
    assert set(new) == set(old)
    for cid, row in new.items():
        added = {k: v for k, v in row.items() if k not in old[cid]}
        assert {k: v for k, v in row.items() if k in old[cid]} == old[cid], cid
        if cid == "C3":  # no record fixes C3's reach facts: its reach stays unknown
            assert added == {}
        else:
            ref = added["reach_modelled_ref"]
            assert {k: v for k, v in added.items() if k != "record_evidence_ref"} == {
                "reach_modelled": True,
                "reach_modelled_ref": ref,
                "reach_modelled_evidence_ref": f"curated:{ref}",  # R3 part 3: its namespaced form
            }, cid
        # R3 part 3: only a row with a property-sourced value cites its record, as curated:<record_ref>.
        sourced = row.get("estimated_effort") is not None or row.get("readiness") is not None
        assert added.get("record_evidence_ref") == (f"curated:{row['record_ref']}" if sourced else None), cid


def test_advances_is_lowered_as_relationship_evidence_from_each_intervention_record() -> None:
    payloads = lower.lower()[0]
    (advances,) = [p["batch"] for p in payloads if p["entity_type"] == "advances"]
    interventions = _interventions(payloads)
    assert [(r["from_id"], r["to_id"]) for r in advances] == sorted(
        (cid, row["objective_id"]) for cid, row in interventions.items()
    )
    for row in advances:
        record_ref = interventions[row["from_id"]]["record_ref"]
        assert row == {
            "from_id": row["from_id"],
            "to_id": row["to_id"],
            "evidence_ref": f"curated:ADVANCES:{row['from_id']}->{row['to_id']}",
            "source_ref": f"curated:{record_ref}",
            "confidence": 1.0,
            "assertion_status": "reported",
            "polarity": "positive",
        }
        path, _, anchor = record_ref.partition("#")
        text = (REPO / path).read_text(encoding="utf-8")
        assert anchor in {_anchor(m) for m in re.findall(r"^#+ (.+)$", text, flags=re.M)}, record_ref
    # The untraced taxonomy edge is gone from the expected content; the evidence edge replaces it.
    edges = lower.expected_content(payloads)["edges"]
    assert sorted(k for k in edges if k.startswith("ADVANCES|")) == sorted(
        f"ADVANCES|{r['from_id']}|{r['to_id']}|{r['evidence_ref']}" for r in advances
    )


def test_every_lowered_edge_carries_a_namespaced_evidence_ref() -> None:
    payloads = lower.lower()[0]
    head = _jsonl(S2R / "manifest.jsonl")[0]
    assert head["evidence_ref_pattern"] == ENTITY_REF_PATTERN
    assert head["edges_without_evidence_ref"] == lower.edges_without_evidence_ref(payloads) == []
    walked = {"ADVANCES", "RESOLVES", "BLOCKS", "DEPENDS_ON", "DELIVERS", "REQUIRES_DECISION"}
    lowered = set()
    for payload in payloads:
        edge_type = lower.EDGE_TYPES.get(payload["entity_type"])
        if edge_type is None:
            continue
        lowered.add(edge_type)
        for row in payload["batch"]:
            assert re.fullmatch(ENTITY_REF_PATTERN, row["evidence_ref"]), (edge_type, row)
    # DEPENDS_ON and DELIVERS: no source supports one (lanes/S2R/LOWER-RECEIPT.md), so none is lowered.
    assert walked & lowered == {"ADVANCES", "RESOLVES", "BLOCKS", "REQUIRES_DECISION"}


def test_every_reach_modelled_value_cites_an_existing_record_heading() -> None:
    refs = {cid: row["reach_modelled_ref"] for cid, row in _interventions(lower.lower()[0]).items()
            if "reach_modelled" in row}  # fmt: skip
    assert sorted(refs) == ["C0", "C1", "C2"]
    for cid, ref in refs.items():
        path, _, anchor = ref.partition("#")
        record = REPO / path
        assert record.is_file(), (cid, ref)
        headings = {_anchor(m) for m in re.findall(r"^#+ (.+)$", record.read_text(encoding="utf-8"), flags=re.M)}
        assert anchor in headings, (cid, ref)


def test_manifest_binds_the_frozen_inputs_and_the_pack_revision() -> None:
    head = _jsonl(S2R / "manifest.jsonl")[0]
    assert head["schema"] == "ceg-dogfood.s2r.lower/v1"
    assert head["tenant"] == "l9-org-r"
    assert head["base"] == {
        "s2_batches_sha256": lower.file_sha256(S2 / "batches.jsonl"),
        "s2_manifest_sha256": lower.file_sha256(S2 / "manifest.jsonl"),
        "s2_curated_sha256": lower.file_sha256(S2 / "curated.yaml"),
        "s2r_overlay_sha256": lower.file_sha256(S2R / "curated-r.yaml"),
        "pack_spec_sha256": lower.file_sha256(REVISION_SPEC),
    }
    # The frozen S1 pack is still the one the S3 record (and so S4) binds.
    record = json.loads(S3_RECORD.read_text(encoding="utf-8"))
    assert record["pack_spec_sha256"] == lower.file_sha256(FROZEN_SPEC)


def test_pack_revision_changes_only_what_r2_and_r3_need() -> None:
    frozen = yaml.safe_load(FROZEN_SPEC.read_text(encoding="utf-8"))
    revision = yaml.safe_load(REVISION_SPEC.read_text(encoding="utf-8"))
    validate_native_bytes(REVISION_SPEC.read_bytes(), "l9-org-r", complete=True)

    assert revision["domain"] == {**frozen["domain"], "id": "l9-org-r", "version": "0.2.0-proposed",
                                  "name": revision["domain"]["name"]}  # fmt: skip

    def intervention(spec: dict[str, Any]) -> dict[str, Any]:
        return next(n for n in spec["ontology"]["nodes"] if n["label"] == "Intervention")

    added = [p for p in intervention(revision)["properties"] if p not in intervention(frozen)["properties"]]
    assert added == [
        {"name": "reach_modelled", "type": "bool"},
        {"name": "reach_modelled_ref", "type": "string"},
        {"name": "reach_modelled_evidence_ref", "type": "string"},  # R3 part 3 (#692)
        {"name": "record_evidence_ref", "type": "string"},
    ]

    def reach(spec: dict[str, Any]) -> dict[str, Any]:
        return next(d for d in spec["scoring"]["dimensions"] if d["name"] == "downstream_reach")

    assert reach(revision)["expression"] == (
        f"CASE WHEN candidate.reach_modelled IS NULL THEN null ELSE {reach(frozen)['expression']} END"
    )
    # GR-EVREF B (#690): the reach also declares the paths its expression walks, as its evidence.
    assert reach(revision)["evidence_edges"] == {
        "paths": [
            [
                {"type": "RESOLVES", "direction": "out", "to_label": "Finding", "where": {"finding_state": "open"}},
                {"type": "BLOCKS", "direction": "out", "to_label": "Capability"},
                {"type": "DEPENDS_ON", "direction": "in", "to_label": "Capability", "min_hops": 0, "max_hops": 3},
            ],
            [
                {"type": "DELIVERS", "direction": "out", "to_label": "Capability"},
                {"type": "DEPENDS_ON", "direction": "in", "to_label": "Capability", "min_hops": 0, "max_hops": 3},
            ],
        ],
        "properties": ["reach_modelled_evidence_ref"],  # R3 part 3 (#692): the record fixing reach
    }
    # R3 part 3 (#692): the property-sourced dimensions cite the record their value comes from.
    for name in ("readiness", "effort_efficiency"):
        (dim,) = [d for d in revision["scoring"]["dimensions"] if d["name"] == name]
        assert dim["evidence_edges"] == {"properties": ["record_evidence_ref"]}, name
    ignored = {"description", "expression", "evidence_edges"}
    assert {k: v for k, v in reach(revision).items() if k not in ignored} == {
        k: v for k, v in reach(frozen).items() if k not in ignored
    }

    # R3: ADVANCES is synced as relationship evidence, not as the interventions taxonomy edge.
    def endpoints(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {e["path"]: e for e in spec["sync"]["endpoints"]}

    frozen_interventions = endpoints(frozen)["/v1/sync/interventions"]
    assert frozen_interventions["taxonomyedges"] == [
        {"field": "objective_id", "edgetype": "ADVANCES", "targetlabel": "Objective", "targetid": "objective_id"}
    ]
    assert endpoints(revision)["/v1/sync/interventions"] == {
        k: v for k, v in frozen_interventions.items() if k != "taxonomyedges"
    }
    assert endpoints(revision)["/v1/sync/advances"] == {
        "path": "/v1/sync/advances",
        "targetedge": "ADVANCES",
        "fromnode": "Intervention",
        "tonode": "Objective",
        "batchstrategy": "UNWINDMERGE",
    }
    assert set(endpoints(revision)) == {*endpoints(frozen), "/v1/sync/advances"}

    def normalized(spec: dict[str, Any]) -> dict[str, Any]:
        spec = json.loads(json.dumps(spec))
        spec.pop("domain")
        spec.pop("sync")  # compared endpoint by endpoint above
        intervention(spec)["properties"] = [p for p in intervention(spec)["properties"] if p not in added]
        for dim in spec["scoring"]["dimensions"]:
            if dim["name"] == "downstream_reach":
                for key in ignored:
                    dim.pop(key, None)  # evidence_edges is on the revision only
            dim.pop("evidence_edges", None)  # readiness and effort: pinned above
        return json.loads(json.dumps(spec).replace('"l9-org-r"', '"l9-org"'))

    assert normalized(revision) == normalized(frozen)
