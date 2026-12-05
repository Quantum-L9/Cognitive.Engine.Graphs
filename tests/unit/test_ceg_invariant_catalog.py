"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, conformance, invariants]
owner: engine-team
status: active
--- /L9_META ---

SCE work order W6: the invariant catalog and the harness surface verify against their declared sources.

Each law's statement must be the verbatim text of its cited source. The source's raw bytes must match
the recorded digest. Each harness entry must name existing top-level code under tests/conformance/,
and none may be a Gate action.
"""

from __future__ import annotations

import ast
import hashlib
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CATALOG = yaml.safe_load((ROOT / "invariants.yaml").read_text(encoding="utf-8"))
SURFACE = yaml.safe_load((ROOT / "contracts/CEG_HARNESS_SURFACE.yaml").read_text(encoding="utf-8"))
SHAPES = yaml.safe_load((ROOT / "contracts/CEG_HARNESS_CONTRACTS.yaml").read_text(encoding="utf-8"))
LAWS = CATALOG["invariants"]
EXCLUDED = CATALOG["excluded"]
CLASSES = {"fixture_replay", "static_inspection", "external_runtime_evidence"}
SUBJECT = ["match", "sync", "outcomes", "resolve", "health-assess", "score"]  # SCE-W1 D-4


def _pointer(document: Any, pointer: str) -> Any:
    for key, index in re.findall(r"(\w+)\[(\d+)\]", pointer):
        document = document[key][int(index)]
    return document


@pytest.mark.unit
def test_catalog_header_and_unique_ids() -> None:
    assert CATALOG["revision"] == "l9.ceg.root/invariants@v1"
    ids = [law["id"] for law in LAWS + EXCLUDED]
    assert len(ids) == len(set(ids)) == 57
    assert len(LAWS) == 56


@pytest.mark.unit
def test_every_must_postcondition_is_asserted_or_excluded() -> None:
    expected = {"CEG-AUDIT-001"}
    for path in sorted((ROOT / "contracts").glob("contract_*.yaml")):
        contract = yaml.safe_load(path.read_text(encoding="utf-8"))
        if contract["level"] == "MUST":
            number = contract["id"].split("-")[1]
            expected |= {f"CEG-C{number}-{k + 1}" for k in range(len(contract["postconditions"]))}
    assert {law["id"] for law in LAWS + EXCLUDED} == expected


@pytest.mark.unit
def test_excluded_law_is_still_contradicted_by_the_engine() -> None:
    """CEG-C13-3 states 13 scoring computations; ComputationType has more. Re-admit it once fixed."""
    from engine.config.schema import ComputationType

    (law,) = EXCLUDED
    assert law["id"] == "CEG-C13-3"
    assert "13 scoring computations" in law["statement"]
    assert len(ComputationType) != 13


@pytest.mark.unit
@pytest.mark.parametrize("law", LAWS + EXCLUDED, ids=[law["id"] for law in LAWS + EXCLUDED])
def test_law_statement_is_verbatim_in_its_source(law: dict[str, Any]) -> None:
    source = law["source"]
    raw = (ROOT / source["path"]).read_bytes()
    assert "sha256:" + hashlib.sha256(raw).hexdigest() == source["digest"], "source bytes changed"
    assert "reason" in law or law["verification_class"] in CLASSES
    line = raw.split(b"\n")[source["line"] - 1].decode()
    if "pointer" in source:
        assert _pointer(yaml.safe_load(raw), source["pointer"]) == law["statement"]
        assert law["statement"].split()[0] in line, "cited line does not start the statement"
    else:
        assert law["statement"] in line


@pytest.mark.unit
@pytest.mark.parametrize("law", LAWS, ids=[law["id"] for law in LAWS])
def test_law_names_an_existing_verifying_test(law: dict[str, Any]) -> None:
    path, *names = law["verified_by"].split("::")
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    defined = {n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef | ast.FunctionDef)}
    assert set(names) <= defined


def _entries() -> list[dict[str, Any]]:
    return SURFACE["harness_controls"] + SURFACE["harness_observations"]


@pytest.mark.unit
def test_harness_surface_refs_are_unique_declared_and_never_gate_actions() -> None:
    assert SURFACE["schema"] == "l9.harness-surface/v1"
    refs = [e.get("control_ref") or e["observation_ref"] for e in _entries()]
    assert len(refs) == len(set(refs))
    shapes = {c["contract_ref"] for c in SHAPES["contracts"]}
    for entry in _entries():
        for key in ("contract_ref", "result_contract_ref"):
            assert key not in entry or entry[key] in shapes
        assert "target_port_ref" not in entry, "CEG declares no port (SCE-W1 D-6)"
    assert not set(refs) & set(SUBJECT)


@pytest.mark.unit
def test_harness_implementation_refs_name_top_level_code_in_the_harness_root() -> None:
    for entry in _entries():
        path, _, symbol = entry["implementation_ref"].partition("::")
        assert path.startswith("tests/conformance/")
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        assert symbol in {
            n.name for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        }


@pytest.mark.unit
def test_gate_registration_observes_the_conformance_subject() -> None:
    from tests.conformance.harness import gate_registration

    observed = gate_registration()
    assert observed["advertised"] == SUBJECT
    assert set(observed["advertised"]) <= set(observed["registered"])


@pytest.mark.unit
def test_feature_flag_control_sets_only_the_declared_flag() -> None:
    from engine.config.settings import settings
    from tests.conformance.harness import set_feature_flag

    before = settings.remote_score_enabled
    try:
        result = set_feature_flag({"flag": "remote_score_enabled", "value": not before})
        assert result == {"flag": "remote_score_enabled", "previous": before, "value": not before}
        assert settings.remote_score_enabled is (not before)
        with pytest.raises(ValueError, match="undeclared flag"):
            set_feature_flag({"flag": "enrich_local_writer_enabled", "value": True})
    finally:
        settings.remote_score_enabled = before
