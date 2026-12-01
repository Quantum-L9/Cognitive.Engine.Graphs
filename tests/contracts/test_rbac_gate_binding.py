"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, contracts, authorization, gate]
owner: engine-team
status: active
--- /L9_META ---

Binds CEG's action surface to the pinned Constellation.Gate caller-policy evidence
(docs/contracts/auth/rbac-policy.yaml AUTH-GATE-03; Constellation.Gate#37 items 1-3).

The receipt, tests/fixtures/gate_evidence/ceg_caller_policy_v1.json, records what
Gate main enforces (merge sha, CI run, matrix test ids, per-action policy rows).
These tests check that CEG still matches it: the actions CEG advertises are exactly
the ones Gate covers, every advertised action has a handler and is admitted by the
production SDK allowlist, admin is admitted at ingress and guarded by admin:write,
and enrich is refused. A drift on either side fails here. No network access.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
import yaml

from tests.contracts._constants import REPO_ROOT

pytestmark = pytest.mark.unit

RECEIPT_PATH = REPO_ROOT / "tests/fixtures/gate_evidence/ceg_caller_policy_v1.json"
ROUTED = "routed"
WHEN_LISTED = "admitted_when_listed"


def _receipt() -> dict[str, Any]:
    return json.loads(RECEIPT_PATH.read_text(encoding="utf-8"))


def _advertised_actions() -> set[str]:
    spec = yaml.safe_load((REPO_ROOT / "engine/spec.yaml").read_text())
    return set(spec["node"]["actions"])


def _prod_allowed_actions() -> set[str]:
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.prod.yml").read_text())
    values = [
        svc["environment"]["L9_ALLOWED_ACTIONS"]
        for svc in compose["services"].values()
        if isinstance(svc.get("environment"), dict) and "L9_ALLOWED_ACTIONS" in svc["environment"]
    ]
    assert len(values) == 1, values
    return {action.strip() for action in values[0].split(",") if action.strip()}


def test_receipt_is_well_formed() -> None:
    r = _receipt()
    assert r["schema"] == "l9.ceg.gate-evidence.caller-policy/v1"
    assert r["gate_repo"] == "Quantum-L9/Constellation.Gate"
    assert re.fullmatch(r"[0-9a-f]{40}", r["merge_sha"])
    assert r["ci"]["head_sha"] == r["merge_sha"]
    assert r["ci"]["conclusion"] == "success"
    assert isinstance(r["ci"]["run_id"], int)
    assert r["ci"]["run_id"] > 0
    assert r["provenance"]["read_by"]
    assert r["provenance"]["read_at"]
    assert r["test_node_ids"]
    assert all(node.startswith(f"{r['test_file']}::test_") for node in r["test_node_ids"])
    assert len(set(r["test_node_ids"])) == len(r["test_node_ids"])


def test_advertised_actions_equal_the_gate_covered_set() -> None:
    r = _receipt()
    advertised = _advertised_actions()
    routed = {action for action, row in r["policy_rows"].items() if row["gate_route"] == ROUTED}
    assert set(r["ceg_advertised_actions"]) == advertised
    assert set(r["seam_actions"]) | set(r["operator_only_actions"]) == advertised
    assert set(r["seam_actions"]).isdisjoint(r["operator_only_actions"])
    assert routed == advertised


def test_every_advertised_action_has_a_handler_and_passes_prod_ingress() -> None:
    from engine.handlers import ACTION_HANDLERS

    advertised = _advertised_actions()
    assert advertised <= set(ACTION_HANDLERS)
    assert advertised <= _prod_allowed_actions()


def test_caller_kind_rows_follow_the_seam_and_operator_split() -> None:
    r = _receipt()
    rows = r["policy_rows"]
    for action in r["seam_actions"]:
        assert rows[action]["worker"] == WHEN_LISTED, action
        assert rows[action]["consumer"] == WHEN_LISTED, action
    for action in r["operator_only_actions"]:
        assert rows[action]["worker"] == "refused_unless_exempt", action
        assert rows[action]["consumer"] == WHEN_LISTED, action
    assert r["worker_exemptions"] == [{"worker": "enrichment-engine", "action": "health-assess"}]
    assert set(r["refused_for_every_ceg_action"]) == {"unlisted_action", "another_tenant", "unsigned_request"}


def test_admin_is_admitted_at_ingress_and_guarded_by_admin_write() -> None:
    from engine.auth.capabilities import ACTION_PERMISSION_MAP
    from engine.handlers import ACTION_HANDLERS

    admin = _receipt()["policy_rows"]["admin"]
    assert admin["gate_route"] == "registration_refused"
    assert "admin" not in _advertised_actions()
    assert admin["ceg_ingress"] == "admitted"
    assert "admin" in _prod_allowed_actions()
    assert "admin" in ACTION_HANDLERS
    assert admin["ceg_guard"] == ACTION_PERMISSION_MAP["admin"] == "admin:write"


def test_enrich_is_refused_by_gate_and_by_prod_ingress() -> None:
    enrich = _receipt()["policy_rows"]["enrich"]
    assert enrich["gate_route"] == "registration_refused"
    assert enrich["ceg_ingress"] == "refused"
    assert "enrich" not in _advertised_actions()
    assert "enrich" not in _prod_allowed_actions()


def test_rbac_contract_cites_the_receipt_sha_and_run() -> None:
    r = _receipt()
    contract = yaml.safe_load((REPO_ROOT / "docs/contracts/auth/rbac-policy.yaml").read_text())
    assert contract["gate_dependency"]["main"] == r["merge_sha"]
    gate_items = {
        item["item"]: item
        for item in contract["required_proof_status"]
        if item["item"]
        in {
            "Gate worker and consumer caller policies pass",
            "Gate main vs PR #31 acceptance evidence separately bound",
        }
    }
    assert len(gate_items) == 2
    for item in gate_items.values():
        assert item["status"] == "verified"
        assert r["merge_sha"] in item["evidence"]
        assert str(r["ci"]["run_id"]) in item["evidence"]
    assert contract["release_ready"] is False
