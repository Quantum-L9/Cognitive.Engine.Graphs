"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, match, contract, evaluation-coordinates]
owner: engine-team
status: active
--- /L9_META ---

CONTRACT-EVALUATION without a graph: the draft match-response schema and ``MatchResponse`` declare
the optional ``evaluation`` (GAP-4) and ``scoring_meta`` keys with the shapes the engine emits, and
refuse malformed values. Real-Neo4j witness: ``tests/integration/test_match_response_contract_flags.py``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from engine.models.payloads import MatchResponse
from tests.fixtures.domain_contracts import PLASTICOS_EXAMPLE_CONTRACT
from tests.fixtures.match_response_contract import _PAYLOADS, draft_response_validator

pytestmark = pytest.mark.unit
CTX = PLASTICOS_EXAMPLE_CONTRACT.context()  # the example's domain admits against it

DIGEST = "a" * 64
EVALUATION = {
    "served_revision": {
        "tenant_id": "plasticos",
        "sha256": DIGEST,
        "version": "1.1.0",
        "stage": None,
        "source": "plain",
    },
    "spec_digest": f"sha256:{DIGEST}",
    "evaluation_id": "e_" + "b" * 64,
}
SCORING_META = {"weights_used": {"polymer_fit": 0.4}, "normalization_applied": False, "raw_max": 0.9, "raw_min": 0.1}


def _example(**extra: Any) -> dict[str, Any]:
    payload = json.loads((_PAYLOADS / "examples" / "match-response.json").read_text(encoding="utf-8"))
    return {**payload, **extra}


def test_the_example_with_both_keys_is_valid() -> None:
    payload = _example(evaluation=EVALUATION, scoring_meta=SCORING_META)
    assert list(draft_response_validator().iter_errors(payload)) == []
    staged = {
        **EVALUATION,
        "served_revision": {**EVALUATION["served_revision"], "stage": "proposed", "source": "receipt"},
    }
    assert draft_response_validator().is_valid(_example(evaluation=staged))


@pytest.mark.parametrize(
    "evaluation",
    [
        {**EVALUATION, "evaluation_id": "e_short"},
        {**EVALUATION, "spec_digest": DIGEST},  # no sha256: prefix
        {**EVALUATION, "served_revision": {**EVALUATION["served_revision"], "source": "disk"}},
        {**EVALUATION, "served_revision": {**EVALUATION["served_revision"], "stage": "draft"}},
        {k: v for k, v in EVALUATION.items() if k != "spec_digest"},
        {**EVALUATION, "extra": 1},
    ],
)
def test_a_malformed_evaluation_is_refused(evaluation: dict[str, Any]) -> None:
    assert not draft_response_validator().is_valid(_example(evaluation=evaluation))
    _s5778_arg2 = _example(evaluation=evaluation)
    with pytest.raises(ValidationError, match="evaluation"):
        MatchResponse.model_validate(_s5778_arg2, context=CTX)


@pytest.mark.parametrize(
    "scoring_meta",
    [
        {"normalization_applied": False},
        {"weights_used": {}, "normalization_applied": False},  # the bounds are always emitted
        {"weights_used": {"x": "heavy"}, "normalization_applied": False},
        {**SCORING_META, "extra": 1},
    ],
)
def test_a_malformed_scoring_meta_is_refused(scoring_meta: dict[str, Any]) -> None:
    assert not draft_response_validator().is_valid(_example(scoring_meta=scoring_meta))
    _s5778_arg1 = _example(scoring_meta=scoring_meta)
    with pytest.raises(ValidationError, match="scoring_meta"):
        MatchResponse.model_validate(_s5778_arg1, context=CTX)


def test_the_model_declares_both_keys_as_optional() -> None:
    assert MatchResponse.model_validate(_example(), context=CTX).evaluation is None
    model = MatchResponse.model_validate(_example(evaluation=EVALUATION, scoring_meta=SCORING_META), context=CTX)
    assert model.evaluation is not None
    assert model.evaluation.model_dump() == EVALUATION  # stage null is kept
    assert model.scoring_meta is not None
    assert model.scoring_meta.weights_used == {"polymer_fit": 0.4}
