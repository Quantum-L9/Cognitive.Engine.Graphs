"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, explanations, gr-3]
owner: engine-team
status: active
--- /L9_META ---

GR-3: the pack's explanation catalog (``DomainSpec.explanations``) rendered onto match rows behind
``match_explanation_catalog_enabled``, against the plasticos design pack, which declares one
(``tests/fixtures/design_packs/plasticos/spec.yaml``). Each row gets ``recommended_actions``: the
catalog actions whose trigger matches the row, in catalog order, deduplicated; ``low_score`` never
fires (no threshold is defined). ``feature_contributions`` follows ``contribution_ordering``.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.settings import Settings
from engine.models.payloads import MatchCandidate
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

FEATURE_GATES = Path(__file__).resolve().parents[2] / "docs" / "FEATURE_GATES.md"


def _spec(name: str = "plasticos"):
    return DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain(name)


def _row(**extra: Any) -> dict[str, Any]:
    return {
        "entity_ref": "res.partner:1",
        "eligible": True,
        "score": 0.4,
        "score_scale": "0_to_1",
        "rank": 1,
        "failed_gates": [],
        "feature_contributions": [
            {"feature_id": "b_feature", "contribution": 0.1, "evidence_refs": []},
            {"feature_id": "a_feature", "contribution": 0.3, "evidence_refs": []},
        ],
        "missing_evidence": [],
        **extra,
    }


def _ids(row: dict[str, Any]) -> list[str]:
    return [a["action_id"] for a in row["recommended_actions"]]


def test_flag_defaults_off_and_is_documented_once_in_the_table() -> None:
    field = Settings.model_fields["match_explanation_catalog_enabled"]
    assert field.annotation is bool
    assert field.default is False
    rows = [
        line
        for line in FEATURE_GATES.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and "`match_explanation_catalog_enabled`" in line
    ]
    assert len(rows) == 1
    assert "`MATCH_EXPLANATION_CATALOG_ENABLED`" in rows[0]
    assert "| `False` |" in rows[0]


def test_actions_follow_the_row_in_catalog_order() -> None:
    from engine.handlers import _apply_explanation_catalog

    clean = _row()
    missing = _row(missing_evidence=["facility.capacity.available_lbs_month"])
    failed = _row(eligible=False, rank=None, score=None, failed_gates=[{"gate_id": "g", "reason": "r"}])
    abstained = _row(eligible=False, rank=None, abstained="insufficient_evidence", missing_evidence=["x"])
    rows = [clean, missing, failed, abstained]
    _apply_explanation_catalog(rows, _spec())
    assert clean["recommended_actions"] == []  # no trigger; low_score never fires
    assert _ids(missing) == ["request_capacity_evidence", "request_contamination_evidence"]
    assert _ids(failed) == ["relax_or_reroute", "exclude_ineligible"]
    assert _ids(abstained) == ["request_capacity_evidence", "request_contamination_evidence", "exclude_ineligible"]
    assert failed["recommended_actions"][0] == {
        "action_id": "relax_or_reroute",
        "when": "failed_gate",
        "message": "Candidate failed a hard gate; do not rank; capture failed_gates reasons.",
    }


def test_contributions_follow_the_catalog_ordering() -> None:
    from engine.handlers import _apply_explanation_catalog

    row = _row()
    _apply_explanation_catalog([row], _spec())  # plasticos: deterministic_feature_id
    assert [c["feature_id"] for c in row["feature_contributions"]] == ["a_feature", "b_feature"]
    spec = _spec()
    score_desc = spec.model_copy(
        update={"explanations": spec.explanations.model_copy(update={"contribution_ordering": "score_desc"})}
    )
    row = _row(feature_contributions=list(reversed(_row()["feature_contributions"])))
    _apply_explanation_catalog([row], score_desc)
    assert [c["feature_id"] for c in row["feature_contributions"]] == ["a_feature", "b_feature"]


def test_a_pack_without_a_catalog_gets_no_key_and_no_reorder() -> None:
    from engine.handlers import _apply_explanation_catalog

    row = _row(missing_evidence=["x"])
    before = copy.deepcopy(row)
    _apply_explanation_catalog([row], _spec("l9-org"))
    assert row == before


def test_the_response_key_is_optional_and_closed() -> None:
    assert "recommended_actions" not in MatchCandidate.model_validate(_row()).model_dump()
    action = {"action_id": "a", "when": "failed_gate", "message": "m"}
    assert MatchCandidate.model_validate(_row(recommended_actions=[action])).model_dump()["recommended_actions"] == [
        action
    ]
    bad = _row(recommended_actions=[{**action, "when": "low_score", "extra": 1}])
    with pytest.raises(ValueError):
        MatchCandidate.model_validate(bad)
