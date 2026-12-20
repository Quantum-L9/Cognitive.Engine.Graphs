"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixture, plasticos, relationship, observed-association, lane-d]
owner: engine-team
status: active
--- /L9_META ---

LANE-D: the PlasticOS relationship mapping (EIE gate G3, UP-9), applied in memory.

The mapping the operator admitted for staging qualification on 2026-12-20: one
observed trade relationship per ordered facility pair, published by Odoo from
closed ``plasticos.load`` rows (pickup site -> delivery site) through EIE's
``observed-association-ingest``. It declares machinery only, on the pack's own
``TRANSACTED_WITH`` edge:

* ``refnamespace: res.partner`` on the Facility node endpoint, so a node id is the
  graph ref Odoo already sends (``res.partner:<id>``);
* one relationship endpoint ``/v1/sync/transacted-with`` (Facility -> Facility)
  whose ``observedfrom`` names the Odoo association key.

The design pack file is not edited here: its bytes are hash-pinned and an open
pull request (#804) owns them. Tests build the mapped pack from the shipped pack
plus this declaration, so the proof runs on the real PlasticOS pack.

``with_relationship_mapping`` declares only what is missing. Once the pack file
itself carries the mapping (the follow-up stacked on #804), it returns the pack
unchanged, so these tests hold before and after that edit, in either merge order.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

PLASTICOS = "plasticos"
FACILITY = "Facility"
EDGE = "TRANSACTED_WITH"
REF_NAMESPACE = "res.partner"
RELATIONSHIP_ENTITY_TYPE = "transacted-with"
RELATIONSHIP_PATH = f"/v1/sync/{RELATIONSHIP_ENTITY_TYPE}"
FACILITY_PATH = "/v1/sync/facilities"

# The association key of a closed-load facility pair (UP-9 (c)); EIE derives the
# same five values from the Odoo request (EIE app/services/crm/odoo_ingress.py).
OBSERVED_KEY: dict[str, Any] = {
    "provider": "odoo",
    "fromobjecttype": "res_partner",
    "toobjecttype": "res_partner",
    "associationcategory": "PLASTICOS_LOAD",
    "associationtypeid": 1,
}


def declares_relationship_endpoint(raw: dict[str, Any]) -> bool:
    """Whether the spec mapping already declares a sync endpoint for the ``TRANSACTED_WITH`` edge."""
    return any(endpoint.get("targetedge") == EDGE for endpoint in raw["sync"]["endpoints"])


def with_relationship_mapping(raw: dict[str, Any]) -> dict[str, Any]:
    """A copy of a PlasticOS spec mapping that declares the LANE-D relationship mapping, once.

    Idempotent: a namespace or an endpoint the mapping already declares is left as it is.
    """
    mapped = copy.deepcopy(raw)
    endpoints: list[dict[str, Any]] = mapped["sync"]["endpoints"]
    facility_endpoints = [endpoint for endpoint in endpoints if endpoint.get("targetnode") == FACILITY]
    if not facility_endpoints:
        msg = "the pack declares no Facility node sync endpoint"
        raise ValueError(msg)
    for endpoint in facility_endpoints:
        endpoint.setdefault("refnamespace", REF_NAMESPACE)
    if not declares_relationship_endpoint(mapped):
        endpoints.append(
            {
                "path": RELATIONSHIP_PATH,
                "method": "POST",
                "targetedge": EDGE,
                "fromnode": FACILITY,
                "tonode": FACILITY,
                "batchstrategy": "UNWINDMERGE",
                "observedfrom": [dict(OBSERVED_KEY)],
            }
        )
    return mapped


def shipped_plasticos_spec() -> dict[str, Any]:
    """The PlasticOS design pack as shipped."""
    loaded: dict[str, Any] = yaml.safe_load((DESIGN_PACKS_ROOT / PLASTICOS / "spec.yaml").read_text(encoding="utf-8"))
    return loaded


def mapped_plasticos_spec() -> dict[str, Any]:
    """The shipped PlasticOS design pack plus the LANE-D relationship mapping."""
    return with_relationship_mapping(shipped_plasticos_spec())


def write_mapped_pack(root: Path) -> Path:
    """Write the mapped pack under ``root/plasticos/spec.yaml`` for a ``DomainPackLoader``; returns ``root``."""
    target = root / PLASTICOS
    target.mkdir(parents=True, exist_ok=True)
    (target / "spec.yaml").write_text(yaml.safe_dump(mapped_plasticos_spec(), sort_keys=False), encoding="utf-8")
    return root


def facility_ref(record_id: int) -> str:
    """The graph ref of an Odoo ``res.partner`` record."""
    return f"{REF_NAMESPACE}:{record_id}"


def observed_row(from_record: int, to_record: int, /, **overrides: Any) -> dict[str, Any]:
    """One onward row as EIE builds it for a closed-load facility pair (one row per ordered pair)."""
    row: dict[str, Any] = {
        "from_id": facility_ref(from_record),
        "to_id": facility_ref(to_record),
        "evidence_ref": f"evidence:odoo:association:{from_record:012d}{to_record:012d}",
        "source_ref": f"odoo:plasticos.load/{from_record}{to_record}#pickup_partner_id->delivery_partner_id",
        "confidence": 1.0,
        "assertion_status": "observed",
        "polarity": "positive",
        "observed_association": dict(OBSERVED_KEY),
    }
    row.update(overrides)
    return row
