"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, outcomes, evaluation-binding, ceg-domain-neutral-dogfood]
owner: engine-team
status: active
--- /L9_META ---

OUTCOME-BIND (VERIFY PREREG F4) on Neo4j Enterprise: with ``outcome_evaluation_binding_enabled``
an outcome that cites the served revision is recorded with its ``evaluation_id`` and
``spec_digest`` on the outcome node; one that cites another revision is refused and writes
nothing. Synthetic ``orbital-logistics`` pack, as the outcomes handler integration tests.
"""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = pytest.mark.integration

ORBITAL = "orbital-logistics"
EVALUATION_ID = "e_" + "b" * 64


async def _outcomes(graph_driver: Any) -> list[dict[str, Any]]:
    return await graph_driver.execute_query(
        cypher="MATCH (o) WHERE o.outcome_id IS NOT NULL "
        "RETURN o.outcome_id AS outcome_id, o.evaluation_id AS evaluation_id, o.spec_digest AS spec_digest",
        parameters={},
        database=ORBITAL,
    )


@pytest.mark.asyncio
async def test_bound_outcome_stores_its_evaluation_and_a_stale_one_writes_nothing(
    engine_deps: Any, graph_driver: Any, clean_db: Any, domain_loader: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import OutcomeEvaluationMismatchError, handle_outcomes

    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", True)
    await graph_driver.execute_write(
        cypher="MERGE (a:OrbitalDepot {entity_id: $aid})", parameters={"aid": "cand-bind"}, database=ORBITAL
    )
    _spec, revision = domain_loader.load_domain_revision(ORBITAL)
    served = f"sha256:{revision['sha256']}"
    base = {"match_id": "q_0123456789ab", "candidate_id": "cand-bind", "outcome": "success"}

    stale = "sha256:" + "0" * 64
    assert stale != served
    with pytest.raises(OutcomeEvaluationMismatchError):
        await handle_outcomes(ORBITAL, {**base, "evaluation_id": EVALUATION_ID, "spec_digest": stale})
    assert await _outcomes(graph_driver) == []

    result = await handle_outcomes(ORBITAL, {**base, "evaluation_id": EVALUATION_ID, "spec_digest": served})
    assert result["status"] == "recorded"
    unbound = await handle_outcomes(ORBITAL, dict(base))
    rows = {row["outcome_id"]: row for row in await _outcomes(graph_driver)}
    assert rows[result["outcome_id"]] == {
        "outcome_id": result["outcome_id"],
        "evaluation_id": EVALUATION_ID,
        "spec_digest": served,
    }
    # No pair, no binding: nothing is invented on an outcome recorded without one.
    assert rows[unbound["outcome_id"]]["evaluation_id"] is None
    assert rows[unbound["outcome_id"]]["spec_digest"] is None


@pytest.mark.asyncio
async def test_keyed_replay_cannot_change_or_add_a_binding(
    engine_deps: Any, graph_driver: Any, clean_db: Any, domain_loader: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import ValidationError, handle_outcomes

    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", True)
    monkeypatch.setattr(settings, "outcome_idempotency_enabled", True)
    _spec, revision = domain_loader.load_domain_revision(ORBITAL)
    served = f"sha256:{revision['sha256']}"
    base = {"match_id": "q_0123456789ab", "candidate_id": "cand-replay", "outcome": "success"}
    bound = {**base, "outcome_id": "outcome-bound", "evaluation_id": EVALUATION_ID, "spec_digest": served}

    assert (await handle_outcomes(ORBITAL, bound)).get("replayed") is None
    assert (await handle_outcomes(ORBITAL, bound))["replayed"] is True
    with pytest.raises(ValidationError, match="different evaluation binding"):
        await handle_outcomes(ORBITAL, {**bound, "evaluation_id": "e_" + "c" * 64})

    unbound = {**base, "outcome_id": "outcome-unbound"}
    await handle_outcomes(ORBITAL, unbound)
    with pytest.raises(ValidationError, match="different evaluation binding"):
        await handle_outcomes(ORBITAL, {**unbound, "evaluation_id": EVALUATION_ID, "spec_digest": served})
    rows = {row["outcome_id"]: row for row in await _outcomes(graph_driver)}
    assert rows["outcome-bound"]["evaluation_id"] == EVALUATION_ID
    assert rows["outcome-unbound"]["evaluation_id"] is None
