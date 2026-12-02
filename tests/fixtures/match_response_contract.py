"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, match, contract]
owner: engine-team
status: active
--- /L9_META ---

Compare a live ``handle_match`` payload with the draft-unpublished response schema.

The checked-in example fixture only proves the schema file is internally usable.
It is not a published interface and it is not the subject of the proof.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

_CEG = Path(__file__).resolve().parents[2]
_PAYLOADS = _CEG / "contracts" / "payloads"
_SCHEMA = _PAYLOADS / "match-response.schema.yaml"


def odoo_consumer_root() -> Path:
    """Pinned Odoo checkout. CI sets L9_ODOO_CONSUMER; a sibling ../odoo is the local default."""
    override = os.environ.get("L9_ODOO_CONSUMER")
    if override:
        return Path(override)
    return _CEG.parent / "odoo"


_OPPORTUNITY = odoo_consumer_root() / "contracts" / "schemas" / "examples" / "supply-opportunity.json"
_REQUEST_FIXTURE = _PAYLOADS / "examples" / "match-request.json"

UNPUBLISHED_REQUIRED = (
    "contract_version",
    "domain",
    "domain_spec_version",
    "model_version",
)


def schema_text() -> str:
    """The schema file as stored. Callers must not rewrite it."""
    return _SCHEMA.read_text(encoding="utf-8")


def frozen_opportunity_quantity() -> dict[str, Any] | None:
    """The approved supply-opportunity example when the sibling checkout is present.

    That file is owned outside this repository. A checkout without it uses the
    in-repo match-request quantity instead of failing collection.
    """
    if not _OPPORTUNITY.is_file():
        return None
    payload = json.loads(_OPPORTUNITY.read_text(encoding="utf-8"))
    quantity = payload["quantity"]
    if not isinstance(quantity, dict):
        msg = "frozen supply opportunity has no quantity object"
        raise TypeError(msg)
    return quantity


def partner_id(entity_ref: object) -> int | None:
    """Integer id from a stored ``res.partner:<integer>`` ref."""
    if not isinstance(entity_ref, str):
        return None
    prefix = "res.partner:"
    suffix = entity_ref.removeprefix(prefix)
    if suffix == entity_ref or not suffix.isdigit():
        return None
    return int(suffix)


def map_match_if_sibling(result: dict[str, Any]) -> Any | None:
    """The unmodified sibling mapper when that checkout is present, else None."""
    mapper = odoo_consumer_root() / "plasticos_gate" / "services" / "gate_mappers.py"
    if not mapper.is_file():
        return None
    import sys

    root = str(mapper.parents[2])
    # CEG-DEEP-FIX: the Odoo root is on sys.path only while the mapper is imported and
    # runs. Left there, its own ``tests`` package shadows CEG's in every process spawned
    # later in the session (spawn copies sys.path), so a worker cannot unpickle its
    # ``tests.integration...`` target (ModuleNotFoundError).
    added = root not in sys.path
    if added:
        sys.path.insert(0, root)
    try:
        from plasticos_gate.services.gate_mappers import map_match_response

        return map_match_response(result)
    finally:
        if added:
            sys.path.remove(root)


def require_unmodified_odoo_mapper(result: dict[str, Any]) -> Any:
    """The sibling mapper. An absent checkout does not count as a passing consumer proof."""
    import pytest

    mapped = map_match_if_sibling(result)
    if mapped is None:
        pytest.fail("G01 consumer proof is NOT_RUN: the sibling Odoo mapper is absent, so this test does not pass")
    return mapped


def diagnostic_request_quantity_lbs() -> float:
    """The draft match-request fixture's quantity, used only to compare with the frozen payload."""
    payload = json.loads(_REQUEST_FIXTURE.read_text(encoding="utf-8"))
    return float(payload["query"]["facts"]["quantity_lbs"])


def _load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        msg = f"schema root must be an object: {path}"
        raise TypeError(msg)
    return data


def _retrieve(uri: str) -> Resource[Any]:
    path = Path(urlparse(uri).path)
    if not path.is_file():
        msg = f"unresolvable schema ref: {uri}"
        raise FileNotFoundError(msg)
    return Resource.from_contents(_load_yaml(path))


def draft_response_validator() -> Draft202012Validator:
    """A validator for the draft schema. The file's ``$id`` and publication marker stay put.

    Relative ``./common.schema.yaml`` refs resolve against the file URI of an in-memory
    copy. That copy is not written back.
    """
    schema = _load_yaml(_SCHEMA)
    schema["$id"] = _SCHEMA.resolve().as_uri()
    registry = Registry(retrieve=_retrieve)
    return Draft202012Validator(schema, registry=registry)


def schema_messages(payload: dict[str, Any]) -> list[str]:
    return [error.message for error in draft_response_validator().iter_errors(payload)]


def example_response_matches_draft_schema() -> bool:
    """The checked-in example is a diagnostic of the schema file, not a live payload."""
    example = _PAYLOADS / "examples" / "match-response.json"
    return bool(draft_response_validator().is_valid(json.loads(example.read_text(encoding="utf-8"))))
