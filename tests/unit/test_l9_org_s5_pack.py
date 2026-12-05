"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-org-s5, admission, ceg-domain-neutral-dogfood, s5]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD lane S5-OUT: the ``l9-org-s5`` overlay pack. It is the frozen S4-R input
``l9-org-r`` byte for byte, except for exactly three declared additions: its own domain id, the
outcome node label S5 writes (``feedbackloop.outcome_node_label``, with ``enabled`` unchanged), and
an outcomes capability for its own subject. ``l9-org`` and ``l9-org-r`` stay untouched because the
S1/S3/S4 and S4-R records bind their digests. The real-graph S5 path is
``tests/integration/test_l9_org_s5_outcome_path.py``.
"""

from __future__ import annotations

import difflib

import pytest

from engine.auth.capabilities import ACTION_PERMISSION_MAP
from engine.config.loader import DomainPackLoader, admission_defects, validate_native_bytes
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

FROZEN_ID = "l9-org-r"
OVERLAY_ID = "l9-org-s5"
FROZEN = DESIGN_PACKS_ROOT / FROZEN_ID / "spec.yaml"
OVERLAY = DESIGN_PACKS_ROOT / OVERLAY_ID / "spec.yaml"
OUTCOME_LABEL = "InterventionOutcome"

# The complete line diff, as (removed, added). Anything else is an undeclared change.
DECLARED_DIFF = (
    (["  id: l9-org-r"], ["  id: l9-org-s5"]),
    (
        ["feedbackloop: {enabled: false}"],
        [
            "  - {name: l9_org_s5_outcomes, actions: ['sync:write'], allowed_subjects: [l9-org-s5]}",
            "feedbackloop: {enabled: false, outcome_node_label: InterventionOutcome}",
        ],
    ),
)


def _diff() -> tuple[tuple[list[str], list[str]], ...]:
    old = FROZEN.read_text(encoding="utf-8").splitlines()
    new = OVERLAY.read_text(encoding="utf-8").splitlines()
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    return tuple((old[i1:i2], new[j1:j2]) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal")


def test_overlay_differs_from_the_frozen_revision_only_by_the_declared_additions() -> None:
    assert _diff() == DECLARED_DIFF


def test_the_outcomes_capability_grants_the_permission_outcomes_requires() -> None:
    assert ACTION_PERMISSION_MAP["outcomes"] == "sync:write"
    spec = DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain(OVERLAY_ID)
    granted = {
        action
        for capability in spec.capabilities
        if OVERLAY_ID in capability.allowed_subjects
        for action in capability.actions
    }
    assert ACTION_PERMISSION_MAP["outcomes"] in granted


def test_overlay_passes_complete_native_admission() -> None:
    from tools.validate_domain import validate_spec

    spec = validate_native_bytes(OVERLAY.read_bytes(), OVERLAY_ID, complete=True)
    assert admission_defects(spec, complete=True) == []
    results, code = validate_spec(OVERLAY, complete=True)
    assert code == 0, results
    assert results == [
        {"check": "native-admission", "status": "PASS", "message": "Domain 'l9-org-s5' admitted (0.2.0-proposed)"}
    ]


def test_runtime_loader_serves_the_overlay_with_its_outcome_label() -> None:
    loader = DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT))
    overlay, frozen = loader.load_domain(OVERLAY_ID), loader.load_domain(FROZEN_ID)
    assert overlay.domain.id == OVERLAY_ID
    assert overlay.feedbackloop.outcome_node_label == OUTCOME_LABEL
    assert overlay.feedbackloop.enabled == frozen.feedbackloop.enabled
    assert frozen.feedbackloop.outcome_node_label is None
