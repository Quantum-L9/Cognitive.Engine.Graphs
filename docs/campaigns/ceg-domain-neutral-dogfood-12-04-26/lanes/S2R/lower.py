"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, l9-org-r, ceg-domain-neutral-dogfood, s2r]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD S2R (S4R-PREREG repair R2): re-lower the S2 snapshot for the
``l9-org-r`` pack revision.

The frozen S2 lowering (``tests/fixtures/design_packs/l9-org/s2-snapshot/lower.py``) runs unchanged
over the same S2c extract and the same ``curated.yaml``, loaded as a private module instance whose
tenant is ``l9-org-r``. S2R adds two kinds of fact:

* R2: ``reach_modelled`` (with ``reach_modelled_ref``) on the interventions ``curated-r.yaml`` lists.
* R3 part 3: ``reach_modelled_evidence_ref`` and, where the row declares effort or readiness,
  ``record_evidence_ref``: the ``curated:<path>`` form of that record, so a dimension can cite it.
* R3 (S2R-ADVANCES): each intervention's ``ADVANCES`` edge to its objective is lowered as relationship
  evidence (``advances`` payload), with an ``evidence_ref`` and the ``source_ref`` of the curated
  record that states the candidate and its objective. The frozen pack writes it as a taxonomy edge
  with no properties, so nothing could cite it. The ``l9-org-r`` pack syncs it through
  ``/v1/sync/advances`` and no longer through the interventions taxonomy.

Every other row is the S2 row. The manifest records the evidence-ref pattern and lists every lowered
edge without a conforming ref (none is fabricated). Pure and deterministic; ``python lower.py``
rewrites ``batches.jsonl`` and ``manifest.jsonl``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
TENANT = "l9-org-r"
S2_SNAPSHOT = ROOT / "tests/fixtures/design_packs/l9-org/s2-snapshot"
PACK = ROOT / "tests/fixtures/design_packs" / TENANT
OVERLAY = HERE / "curated-r.yaml"
SCHEMA = "ceg-dogfood.s2r.lower/v1"
# engine/models/payloads.py ENTITY_REF_PATTERN: the namespaced ref match evidence fields accept.
ENTITY_REF_PATTERN = r"^[a-z0-9_.-]+:[^\s]+$"


def _load_s2() -> Any:
    """A private instance of the frozen S2 lowering, retargeted at this tenant (S2 module untouched)."""
    spec = importlib.util.spec_from_file_location("l9_org_s2r_base_lower", S2_SNAPSHOT / "lower.py")
    if spec is None or spec.loader is None:
        msg = f"cannot load the frozen S2 lowering from {S2_SNAPSHOT / 'lower.py'}"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.TENANT = TENANT
    return module


s2 = _load_s2()
_s2_expected_content = s2.expected_content
s2.EDGE_TYPES = {**s2.EDGE_TYPES, "advances": "ADVANCES"}
NODE_TYPES = s2.NODE_TYPES
EDGE_TYPES = s2.EDGE_TYPES
canonical = s2.canonical
sha256 = s2.sha256


def expected_content(payloads: list[dict]) -> dict[str, dict[str, str]]:
    """S2's expected content without the untraced taxonomy ADVANCES edges l9-org-r no longer writes."""
    content = _s2_expected_content(payloads)
    edges = {k: v for k, v in content["edges"].items() if not (k.startswith("ADVANCES|") and k.endswith("|None"))}
    return {"nodes": content["nodes"], "edges": edges}


s2.expected_content = expected_content  # the private instance's manifest_rows uses this content


def file_sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def overlay(path: Path = OVERLAY) -> dict[str, str]:
    """``intervention_id -> reach_modelled_ref`` from ``curated-r.yaml``."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    root = data["record_root"]
    refs: dict[str, str] = {}
    for entry in data["reach_modelled"]:
        if entry["intervention_id"] in refs:
            msg = f"curated-r.yaml lists {entry['intervention_id']} twice"
            raise ValueError(msg)
        refs[entry["intervention_id"]] = f"{root}/{entry['record_ref']}"
    return refs


def lower(overlay_path: Path = OVERLAY) -> tuple[list[dict], dict]:
    """Return ``(payloads, skipped)``: the S2 payloads plus the ``reach_modelled`` facts."""
    payloads, skipped = s2.lower()
    refs = overlay(overlay_path)
    seen: set[str] = set()
    for payload in payloads:
        if payload["entity_type"] != "interventions":
            continue
        for row in payload["batch"]:
            ref = refs.get(row["intervention_id"])
            if ref is not None:
                row["reach_modelled"] = True
                row["reach_modelled_ref"] = ref
                seen.add(row["intervention_id"])
                row["reach_modelled_evidence_ref"] = f"curated:{ref}"
            if row.get("estimated_effort") is not None or row.get("readiness") is not None:
                # R3 part 3: the curated record a property-sourced value comes from, namespaced
                # as the ADVANCES source_ref is. Only where such a value exists.
                row["record_evidence_ref"] = f"curated:{row['record_ref']}"
    missing = sorted(set(refs) - seen)
    if missing:
        msg = f"curated-r.yaml names interventions S2 does not lower: {missing}"
        raise ValueError(msg)
    payloads.append({"entity_type": "advances", "batch": advances_rows(payloads)})
    return payloads, skipped


def advances_rows(payloads: list[dict]) -> list[dict]:
    """One ADVANCES row per intervention, cited to the curated record that states it."""
    rows = []
    for payload in payloads:
        if payload["entity_type"] != "interventions":
            continue
        for node in payload["batch"]:
            iid, objective = node["intervention_id"], node["objective_id"]
            rows.append(
                s2._edge_row(  # the frozen S2 row shape, reused unchanged
                    iid,
                    objective,
                    f"curated:ADVANCES:{iid}->{objective}",
                    source=f"curated:{node['record_ref']}",
                    conf=1.0,
                    status="reported",
                    rev=None,
                )
            )
    return sorted(rows, key=lambda row: row["evidence_ref"])


def edges_without_evidence_ref(payloads: list[dict]) -> list[str]:
    """``TYPE|from|to`` of every lowered edge whose evidence_ref is absent or not a namespaced ref."""
    missing = []
    for payload in payloads:
        if payload["entity_type"] not in EDGE_TYPES:
            continue
        for row in payload["batch"]:
            ref = row.get("evidence_ref")
            if not isinstance(ref, str) or re.fullmatch(ENTITY_REF_PATTERN, ref) is None:
                missing.append(f"{EDGE_TYPES[payload['entity_type']]}|{row['from_id']}|{row['to_id']}")
    return sorted(missing)


def manifest_rows(payloads: list[dict], skipped: dict) -> list[dict]:
    """The S2 manifest shape, plus the inputs this revision is bound to."""
    rows = s2.manifest_rows(payloads, skipped)
    head = {**rows[0], "schema": SCHEMA, "tenant": TENANT}
    head["base"] = {
        "s2_batches_sha256": file_sha256(S2_SNAPSHOT / "batches.jsonl"),
        "s2_manifest_sha256": file_sha256(S2_SNAPSHOT / "manifest.jsonl"),
        "s2_curated_sha256": file_sha256(S2_SNAPSHOT / "curated.yaml"),
        "s2r_overlay_sha256": file_sha256(OVERLAY),
        "pack_spec_sha256": file_sha256(PACK / "spec.yaml"),
    }
    head["reach_modelled"] = overlay()
    head["evidence_ref_pattern"] = ENTITY_REF_PATTERN
    head["edges_without_evidence_ref"] = edges_without_evidence_ref(payloads)
    return [head, *rows[1:]]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    meta = {"l9_schema": 1, "origin": "engine-specific", "engine": "graph", "layer": ["test"],
            "tags": ["test", "fixtures", "l9-org-r", "ceg-domain-neutral-dogfood", "s2r"], "owner": "engine-team",
            "status": "active"}  # fmt: skip
    lines = [json.dumps({"_l9_meta": meta}), *(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    payloads, skipped = lower()
    write_jsonl(HERE / "batches.jsonl", payloads)
    write_jsonl(HERE / "manifest.jsonl", manifest_rows(payloads, skipped))


if __name__ == "__main__":
    main()
