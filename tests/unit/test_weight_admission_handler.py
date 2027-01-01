"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, feedback, admin, governance]
owner: engine-team
status: active
--- /L9_META ---

Admin ``apply_weight_proposal``: three forms that never mix (WP5, FEATURE_GATES §34).

* ``{current_weights, proposed_weights}`` computes what it always computed and
  says ``persisted: false``; it never reaches the graph, whatever the flags.
* ``{recalculation_id, approver, reason}`` and ``{revert_recalculation_id, ...}``
  answer ``disabled`` unless ``learned_weight_admission_enabled`` is on.
* A payload mixing the forms, or a malformed one, is a ``ValidationError``.

The admission rules themselves are in ``tests/unit/test_weight_admission.py``
and ``tests/unit/test_weight_admission_revert.py``;
the existing ``tests/unit/test_wave2_handlers.py`` cases for this subaction run
unmodified.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock

import pytest

from engine.auth.capabilities import ACTION_PERMISSION_MAP
from engine.config.schema import CapabilitySpec
from engine.config.settings import Settings, settings
from engine.handlers import ValidationError, handle_admin, init_dependencies
from engine.state import get_state
from tests.unit.test_signal_weights import _spec_with_dimensions
from tests.unit.test_weight_admission import _GEO, _PRICE, _RID, _TENANT, _Graph

pytestmark = pytest.mark.unit

_LEGACY = {"subaction": "apply_weight_proposal", "proposed_weights": {"geo": 0.02}, "current_weights": {"geo": 0.25}}
_ADMIT = {"subaction": "apply_weight_proposal", "recalculation_id": _RID, "approver": "ops lead", "reason": "reviewed"}
_REVERT = {
    "subaction": "apply_weight_proposal",
    "revert_recalculation_id": _RID,
    "approver": "ops lead",
    "reason": "rolled back",
}


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Graph]:
    """Handler wiring over the in-memory graph, with the feedback loop effective and admission on."""
    monkeypatch.setattr(settings, "feedback_enabled", True)
    monkeypatch.setattr(settings, "learned_weight_admission_enabled", True)
    driver = _Graph()
    loader = MagicMock()
    loader.load_domain.return_value = _spec_with_dimensions()
    get_state().reset()
    init_dependencies(driver, loader)  # type: ignore[arg-type]
    yield driver
    get_state().reset()


def test_the_flag_ships_off() -> None:
    # Admission ships on since founder decision D2 (2026-12-31); auto-apply and boost stay off.
    assert Settings.model_fields["learned_weight_admission_enabled"].default is True
    assert Settings.model_fields["learned_weight_auto_apply_enabled"].default is False
    assert Settings.model_fields["feedback_boost_propagation_enabled"].default is False


class TestComputedFormNeverPersists:
    @pytest.mark.parametrize("admission_enabled", [False, True])
    async def test_returns_what_it_always_returned_plus_persisted_false(
        self, graph: _Graph, monkeypatch: pytest.MonkeyPatch, admission_enabled: bool
    ) -> None:
        monkeypatch.setattr(settings, "learned_weight_admission_enabled", admission_enabled)
        graph.store(_GEO, 1.0)

        result = await handle_admin(_TENANT, dict(_LEGACY))

        assert result == {
            "status": "weights_applied",
            "new_weights": {"geo": pytest.approx(0.27)},
            "persisted": False,
            "subaction": "apply_weight_proposal",
        }
        # Absolute weights clamped to [0, 1] are not multipliers: nothing reaches the graph.
        assert graph.statements == []
        assert graph.transactions == 0
        assert graph.weight(_GEO) == 1.0

    @pytest.mark.parametrize("admission_enabled", [False, True])
    @pytest.mark.parametrize("extra", [{"approver": "ops"}, {"reason": "why"}, {"dimensions": [_GEO]}])
    async def test_keys_it_never_read_are_still_ignored(
        self, graph: _Graph, monkeypatch: pytest.MonkeyPatch, extra: dict[str, Any], admission_enabled: bool
    ) -> None:
        """Only a recalculation key selects a persisting form: this payload computed before and computes now."""
        monkeypatch.setattr(settings, "learned_weight_admission_enabled", admission_enabled)

        result = await handle_admin(_TENANT, {**_LEGACY, **extra})

        assert (result["status"], result["persisted"]) == ("weights_applied", False)
        assert result["new_weights"] == {"geo": pytest.approx(0.27)}
        assert graph.statements == []

    async def test_missing_weights_are_still_the_original_error(self, graph: _Graph) -> None:
        with pytest.raises(ValidationError, match="Missing required field 'proposed_weights'"):
            await handle_admin(_TENANT, {"subaction": "apply_weight_proposal"})
        with pytest.raises(ValidationError, match="Missing required field 'current_weights'"):
            await handle_admin(_TENANT, {"subaction": "apply_weight_proposal", "proposed_weights": {}})
        with pytest.raises(ValidationError, match="Missing required field 'proposed_weights'"):
            await handle_admin(_TENANT, {"subaction": "apply_weight_proposal", "approver": "ops", "reason": "why"})


class TestFlagOff:
    @pytest.mark.parametrize("payload", [_ADMIT, _REVERT], ids=["admit", "revert"])
    async def test_a_persisting_form_is_disabled_and_reads_nothing(
        self, graph: _Graph, monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]
    ) -> None:
        monkeypatch.setattr(settings, "learned_weight_admission_enabled", False)
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)

        result = await handle_admin(_TENANT, dict(payload))

        assert result["status"] == "disabled"
        assert result["persisted"] is False
        assert "LEARNED_WEIGHT_ADMISSION_ENABLED" in result["message"]
        assert result["subaction"] == "apply_weight_proposal"
        assert graph.statements == []
        assert graph.weight(_GEO) == 1.0

    async def test_a_pack_that_learns_no_weights_admits_none_but_can_still_revert(self, graph: _Graph) -> None:
        """The scorer reads learned weights only when the pack's signal_weights is on."""
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.candidate(_PRICE, status="no_recorded_scores")
        admitted = await handle_admin(_TENANT, {**_ADMIT, "dimensions": [_GEO]})
        assert admitted["status"] == "weights_admitted"
        learning = get_state().domain_loader.load_domain.return_value
        loop = learning.feedbackloop
        switched_off = loop.model_copy(
            update={"signal_weights": loop.signal_weights.model_copy(update={"enabled": False})}
        )
        get_state().domain_loader.load_domain.return_value = learning.model_copy(update={"feedbackloop": switched_off})
        statements = list(graph.statements)

        refused = await handle_admin(_TENANT, {**_ADMIT, "dimensions": [_PRICE]})

        assert refused["status"] == "disabled"
        assert refused["persisted"] is False
        assert "feedbackloop.signal_weights.enabled" in refused["message"]
        assert graph.statements == statements
        # A weight admitted while the pack was learning can still be taken back.
        reverted = await handle_admin(_TENANT, dict(_REVERT))
        assert reverted["status"] == "weights_reverted"
        assert graph.weight(_GEO) == 1.0

    @pytest.mark.parametrize("payload", [_LEGACY, _ADMIT, _REVERT], ids=["computed", "admit", "revert"])
    async def test_the_feedback_predicate_still_comes_first(
        self, graph: _Graph, monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]
    ) -> None:
        monkeypatch.setattr(settings, "feedback_enabled", False)

        result = await handle_admin(_TENANT, dict(payload))

        assert result["status"] == "disabled"
        assert "FEEDBACK_ENABLED" in result["message"]
        assert graph.statements == []


class TestForms:
    @pytest.mark.parametrize("admission_enabled", [False, True])
    @pytest.mark.parametrize("extra", [{"recalculation_id": _RID}, {"revert_recalculation_id": _RID}])
    async def test_mixing_the_forms_is_a_validation_error(
        self, graph: _Graph, monkeypatch: pytest.MonkeyPatch, extra: dict[str, Any], admission_enabled: bool
    ) -> None:
        monkeypatch.setattr(settings, "learned_weight_admission_enabled", admission_enabled)
        with pytest.raises(ValidationError, match="not both"):
            await handle_admin(_TENANT, {**_LEGACY, **extra})
        assert graph.statements == []

    @pytest.mark.parametrize(
        ("payload", "message"),
        [
            ({**_ADMIT, "approver": " "}, "'approver'"),
            ({k: v for k, v in _ADMIT.items() if k != "reason"}, "'reason'"),
            ({**_ADMIT, "dimensions": ["not a label"]}, "invalid dimension name"),
            ({**_ADMIT, "revert_recalculation_id": _RID}, "not both"),
            ({**_REVERT, "revert_recalculation_id": 7}, "'revert_recalculation_id'"),
        ],
    )
    async def test_a_malformed_persisting_request_is_a_validation_error(
        self, graph: _Graph, payload: dict[str, Any], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message) as refusal:
            await handle_admin(_TENANT, payload)
        assert (refusal.value.action, refusal.value.tenant) == ("admin", _TENANT)
        assert graph.statements == []

    @pytest.mark.parametrize("payload", [_ADMIT, _REVERT], ids=["admit", "revert"])
    async def test_an_unknown_recalculation_is_a_validation_error(self, graph: _Graph, payload: dict[str, Any]) -> None:
        with pytest.raises(ValidationError, match=f"recalculation '{_RID}'"):
            await handle_admin(_TENANT, dict(payload))
        assert graph.transactions == 0


class TestFlagOn:
    async def test_admit_then_revert_through_the_handler(self, graph: _Graph) -> None:
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.candidate(_PRICE, status="no_recorded_scores")

        refused = await handle_admin(_TENANT, dict(_ADMIT))
        assert refused["status"] == "weight_admission_refused"
        assert refused["subaction"] == "apply_weight_proposal"
        assert graph.weight(_GEO) == 1.0

        admitted = await handle_admin(_TENANT, {**_ADMIT, "dimensions": [_GEO]})
        assert admitted["status"] == "weights_admitted"
        assert admitted["persisted"] is True
        assert graph.weight(_GEO) == 1.4

        reverted = await handle_admin(_TENANT, dict(_REVERT))
        assert reverted["status"] == "weights_reverted"
        assert reverted["dimensions"][0]["reverts_change_id"] == admitted["change_id"]
        assert graph.weight(_GEO) == 1.0

    async def test_a_store_that_cannot_serialize_admissions_is_an_execution_error(self, graph: _Graph) -> None:
        from neo4j.exceptions import ClientError

        from engine.handlers import ExecutionError

        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)
        graph.raise_on_constraint = ClientError("ConstraintCreationFailed")

        with pytest.raises(ExecutionError, match="could not create the constraint") as failure:
            await handle_admin(_TENANT, {**_ADMIT, "dimensions": [_GEO]})

        assert (failure.value.action, failure.value.tenant) == ("admin", _TENANT)
        assert "ConstraintCreationFailed" in str(failure.value.detail)
        assert graph.weight(_GEO) == 1.0

    async def test_the_spec_and_tenant_are_the_packet_tenants_own(self, graph: _Graph) -> None:
        """The recalculation is looked up under the caller's tenant and database only."""
        graph.candidate(_GEO, tenant="another-tenant")

        with pytest.raises(ValidationError, match="No recorded recalculation"):
            await handle_admin(_TENANT, dict(_ADMIT))

        get_state().domain_loader.load_domain.assert_called_with(_TENANT)


class TestAuthorization:
    def test_admission_needs_the_admin_write_capability(self) -> None:
        assert ACTION_PERMISSION_MAP["admin"] == "admin:write"
        assert ACTION_PERMISSION_MAP["apply_weight_proposal"] == "admin:write"

    async def test_a_tenant_without_admin_write_is_refused_before_anything_is_read(
        self, graph: _Graph, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "l9_env", "prod")
        monkeypatch.setattr(settings, "capability_auth_enabled", True)
        get_state()._tenant_allowlist = {_TENANT}
        spec = _spec_with_dimensions().model_copy(
            update={"capabilities": [CapabilitySpec(name="admins", actions=["admin:write"], allowed_subjects=["x"])]}
        )
        get_state().domain_loader.load_domain.return_value = spec
        graph.store(_GEO, 1.0)
        graph.candidate(_GEO, new=1.4)

        with pytest.raises(ValidationError, match="lacks capability 'admin:write'"):
            await handle_admin(_TENANT, dict(_ADMIT))

        assert graph.statements == []
        assert graph.weight(_GEO) == 1.0
