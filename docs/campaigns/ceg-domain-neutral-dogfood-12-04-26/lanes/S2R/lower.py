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
tenant is ``l9-org-r``. S2R adds exactly one kind of fact: ``reach_modelled`` (with
``reach_modelled_ref``) on the interventions ``curated-r.yaml`` lists. Every other row is the S2 row.
Pure and deterministic; ``python lower.py`` rewrites ``batches.jsonl`` and ``manifest.jsonl``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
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
NODE_TYPES = s2.NODE_TYPES
EDGE_TYPES = s2.EDGE_TYPES
canonical = s2.canonical
sha256 = s2.sha256
expected_content = s2.expected_content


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
    missing = sorted(set(refs) - seen)
    if missing:
        msg = f"curated-r.yaml names interventions S2 does not lower: {missing}"
        raise ValueError(msg)
    return payloads, skipped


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
