"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-facts, releases, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

``tools/lower_deployment_receipts.py`` without a graph: what it refuses, what it leaves out, and that its rows keep the
engine's row contract. The answers themselves are proved on a real graph in
``tests/integration/test_l9_facts_releases.py``. Every input is synthetic.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import validate_native_bytes
from engine.sync.generator import normalize_relationship_rows
from tests.fixtures.l9_facts.releases import synthetic as syn
from tools import lower_deployment_receipts as lowering

pytestmark = pytest.mark.unit

PACK = syn.PACK_ROOT / syn.TENANT / "spec.yaml"
LATER = "2031-01-07T10:00:00Z"


def _lower(recorder: syn.Recorder, **how: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    return lowering.lower(recorder.index(**how), recorder.root)


def _rows(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for payload in payloads if payload["entity_type"] == entity_type for row in payload["batch"]]


def test_any_order_and_any_repetition_give_identical_facts(tmp_path: Path) -> None:
    recorder = syn.first_example(tmp_path)
    failed = syn.receipt(syn.C110, LATER, status="FAIL")
    recorder.artifact(failed).artifact(failed, observed=syn.observation(failed, "unknown"))
    payloads, account = _lower(recorder)
    for how in ({"backwards": True}, {"twice": True}, {"backwards": True, "twice": True}):
        again, other = _lower(recorder, **how)
        assert again == payloads
        assert other["content_sha256"] == account["content_sha256"]


def test_a_receipt_whose_digest_does_not_verify_is_refused_by_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = {**syn.receipt(syn.C110, LATER, status="FAIL"), "status": "PASS"}
    recorder = syn.first_example(tmp_path).artifact(changed)
    argv = ["--index", str(recorder.index()), "--out", "out", "--root", str(tmp_path)]
    assert lowering.main(argv) == 1
    assert changed["receipt_digest"] in capsys.readouterr().err
    assert not (tmp_path / "out").exists()  # the run is refused whole


@pytest.mark.parametrize("fault", ["content", "other receipt"])
def test_an_observation_that_does_not_verify_is_refused(tmp_path: Path, fault: str) -> None:
    failed = syn.receipt(syn.C110, LATER, status="FAIL")
    observed = syn.observation(syn.receipt(syn.C100, LATER) if fault == "other receipt" else failed, "rolled_back")
    if fault == "content":
        observed["event"]["outcome_kind"] = "no_effect"
    recorder = syn.Recorder(tmp_path).artifact(failed, observed=observed)
    with pytest.raises(lowering.LoweringError, match="observation"):
        _lower(recorder)


def test_what_changes_no_release_is_counted_and_not_lowered(tmp_path: Path) -> None:
    recorder = syn.Recorder(tmp_path).artifact(syn.receipt(syn.C100, LATER, kind="operation")).artifact()
    index = recorder.index({"kind": "receipt-artifact", "path": "deployment-receipts-1", "expired": True})
    payloads, account = lowering.lower(index, tmp_path)
    assert payloads == []
    assert account["not_lowered"] == {
        "artifact without a receipt": 1,
        "expired artifact": 1,
        "receipt l9.operation-receipt/v1": 1,
    }


def test_steps_and_error_texts_are_not_lowered(tmp_path: Path) -> None:
    recorder = syn.first_example(tmp_path)
    recorder.artifact(syn.receipt(syn.C110, LATER, status="FAIL", steps=[syn.restored_step(syn.C100)]))
    text = json.dumps(_lower(recorder)[0])
    for private in ("synthetic failure", "not automatically rolled back"):
        assert private not in text


def test_previous_release_of_a_deployment_is_not_read_as_what_ran(tmp_path: Path) -> None:
    previous = {"source_commit_sha": syn.STRAY, "image_ref": syn.image(syn.STRAY)}
    recorder = syn.Recorder(tmp_path).artifact(syn.receipt(syn.C110, LATER, previous_release=previous))
    assert syn.STRAY not in json.dumps(_lower(recorder)[0])


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"status": "MAYBE"}, "unknown status"),
        ({"completed_at": "2031-01-07T10:00:00"}, "UTC offset"),
        ({"completed_at": "yesterday"}, "ISO-8601"),
        ({"source_commit_sha": "main"}, "commit"),
        ({"image_ref": "ghcr.io/example-org/widget-press:latest"}, "image_ref"),
        ({"environment": None}, "environment"),
    ],
)
def test_a_receipt_outside_the_contract_is_refused(tmp_path: Path, changes: dict[str, Any], message: str) -> None:
    recorder = syn.Recorder(tmp_path).artifact(syn.receipt(syn.C100, **{"completed_at": LATER, **changes}))
    with pytest.raises(lowering.LoweringError, match=message):
        _lower(recorder)


@pytest.mark.parametrize(
    "entry",
    [
        {"kind": "guess", "path": "x"},
        {"kind": "receipt-artifact"},
        {"kind": "receipt-artifact", "path": "absent"},
        {"kind": "receipt-artifact", "path": "../outside"},
    ],
)
def test_an_index_line_that_names_no_input_refuses_the_run(tmp_path: Path, entry: dict[str, str]) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "outside").mkdir()
    index = syn.Recorder(root).index(entry)
    assert lowering.main(["--index", str(index), "--out", "out", "--root", str(root)]) == 1
    assert not (root / "out").exists()


def test_the_pack_admits_every_row_and_every_row_names_its_evidence(tmp_path: Path) -> None:
    recorder = syn.first_example(tmp_path)
    recorder.artifact(syn.receipt(syn.C110, LATER, status="FAIL", steps=[syn.restored_step(syn.C100)]))
    recorder.artifact(syn.rollback(syn.C100, syn.C110, "2031-01-08T10:00:00Z"))
    payloads, account = _lower(recorder)
    spec = validate_native_bytes(PACK.read_bytes(), syn.TENANT)
    endpoints = {endpoint.path.rsplit("/", 1)[1]: endpoint for endpoint in spec.sync.endpoints}
    assert list(endpoints) == [*lowering.NODE_TYPES, *lowering.EDGE_TYPES]
    declared = {node.label: {prop.name for prop in node.properties} for node in spec.ontology.nodes}
    ids = {key: {row[key] for row in _rows(payloads, t)} for t, (_, key) in lowering.NODE_TYPES.items()}
    known = set().union(*ids.values())
    for entity_type, (label, key) in lowering.NODE_TYPES.items():
        assert (endpoints[entity_type].targetnode, endpoints[entity_type].idproperty) == (label, key)
        for row in _rows(payloads, entity_type):
            assert set(row) <= declared[label]
    references = []
    for entity_type, edge_type in lowering.EDGE_TYPES.items():
        assert endpoints[entity_type].targetedge == edge_type
        rows = _rows(payloads, entity_type)
        assert rows, f"no {entity_type} row to check"
        normalize_relationship_rows(rows)
        for row in rows:
            assert {row["from_id"], row["to_id"]} <= known
            assert row["evidence_ref"].startswith(f"{row['from_id']}/")
            references.append(row["evidence_ref"])
    assert len(references) == len(set(references))
    assert sum(account["counts"].values()) == sum(len(payload["batch"]) for payload in payloads)


def test_the_command_writes_the_batches_and_the_account(tmp_path: Path) -> None:
    recorder = syn.first_example(tmp_path)
    index = recorder.index()
    assert lowering.main(["--index", str(index), "--out", "out", "--root", str(tmp_path)]) == 0
    lines = (tmp_path / "out" / "batches.jsonl").read_text(encoding="utf-8").splitlines()
    payloads, account = lowering.lower(index, tmp_path)
    assert [json.loads(line) for line in lines] == payloads
    assert json.loads((tmp_path / "out" / "account.json").read_text(encoding="utf-8")) == account
