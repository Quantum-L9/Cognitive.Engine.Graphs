"""TASK-061: canonical-projection + outcome-feedback schema producer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from engine.models.payloads import (
    CanonicalProjection,
    OutcomeFeedback,
    OutcomeFeedbackStore,
)
from tests.fixtures.domain_contracts import PLASTICOS_EXAMPLE_CONTRACT

ROOT = Path(__file__).resolve().parents[2]
CTX = PLASTICOS_EXAMPLE_CONTRACT.context()
PAYLOADS = ROOT / "contracts" / "payloads"
EXAMPLES = PAYLOADS / "examples"
NEGATIVES = PAYLOADS / "negative_examples"

SCHEMA_FILES = (
    "common.schema.yaml",
    "canonical-projection.schema.yaml",
    "outcome-feedback.schema.yaml",
    "sync-projection.schema.yaml",
)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.unit
def test_schema_files_exist() -> None:
    for name in SCHEMA_FILES:
        assert (PAYLOADS / name).is_file(), name


@pytest.mark.unit
def test_canonical_projection_fixture_validates() -> None:
    CanonicalProjection.model_validate(_load(EXAMPLES / "canonical-projection.json"), context=CTX)


@pytest.mark.unit
def test_outcome_feedback_fixture_validates() -> None:
    OutcomeFeedback.model_validate(_load(EXAMPLES / "outcome-feedback.json"), context=CTX)


@pytest.mark.unit
def test_canonical_rejects_transport_field() -> None:
    data = _load(NEGATIVES / "canonical-projection-transport-field.json")
    with pytest.raises(ValidationError):
        CanonicalProjection.model_validate(data, context=CTX)


@pytest.mark.unit
def test_outcome_rejects_unknown_type() -> None:
    data = _load(NEGATIVES / "outcome-feedback-unknown-type.json")
    # The example fails for its outcome_type alone (#642: its idempotency_key is a placeholder).
    with pytest.raises(ValidationError, match="outcome_type 'won_deal' is not declared by domain 'plasticos'"):
        OutcomeFeedback.model_validate(data, context=CTX)


@pytest.mark.unit
def test_outcome_feedback_idempotent_replay() -> None:
    feedback = OutcomeFeedback.model_validate(_load(EXAMPLES / "outcome-feedback.json"), context=CTX)
    store = OutcomeFeedbackStore()
    first = store.apply(feedback)
    assert first.accepted == ["example-idempotency-key-accepted"]
    assert first.reused == []
    second = store.apply(feedback)
    assert second.accepted == []
    assert second.reused == ["example-idempotency-key-accepted"]
    assert store.get("example-idempotency-key-accepted") is not None
