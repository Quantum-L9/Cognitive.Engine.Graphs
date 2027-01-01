"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, contracts]
owner: engine-team
status: active
--- /L9_META ---

Presence of a truthful architectural contract is NOT operational completion.

Each of the six architectural capabilities is in exactly one lifecycle state:

* OPEN (``OPEN_GAPS``): its contract YAML stays ``observed_in_this_pack: false``
  and a strict-xfail probe asserts the missing behaviour. Where the behaviour is
  testable in CEG the probe exercises code, so it XPASSes (and fails CI) when
  the code lands, not when someone edits a YAML. Capabilities whose behaviour
  does not exist anywhere yet keep a contract-flag probe and name the issue
  that tracks the missing work.
* CLOSED (``CLOSED_GAPS``): the YAML is ``operational_verified`` with a CI run
  id and a receipt naming the real behaviour tests, which must exist.

Closing a capability is one edit: move its path from ``OPEN_GAPS`` to
``CLOSED_GAPS`` (with its behaviour tests). The companion evidence test, the
probe and the closure check all key off those two maps.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import yaml

from tests.contracts._constants import CONTRACTS_ROOT, REPO_ROOT

pytestmark = pytest.mark.unit

TOOLS = ("match", "sync", "admin", "outcomes", "resolve", "enrich")

ALL_ARCH = frozenset(
    {
        "eval/eval-pipeline.yaml",
        "eval/benchmarks.yaml",
        "feedback/convergence-loop.yaml",
        "observability/otel-traces.yaml",
        "observability/slo-definitions.yaml",
        "auth/rbac-policy.yaml",
    }
)

# path -> where the missing work is tracked.
OPEN_GAPS: dict[str, str] = {
    "eval/eval-pipeline.yaml": "Quantum-L9/Cognitive.Engine.Graphs#440",
    "eval/benchmarks.yaml": "Quantum-L9/Cognitive.Engine.Graphs#440",
    "observability/otel-traces.yaml": "Quantum-L9/Cognitive.Engine.Graphs#441, Quantum-L9/Gate_SDK#75",
    "observability/slo-definitions.yaml": "Quantum-L9/Cognitive.Engine.Graphs#441, Quantum-L9/Gate_SDK#75",
}

# path -> behaviour test node ids ("tests/...py::Class::test" or "tests/...py::test")
# that the contract's runtime_test_receipt must list.
CLOSED_GAPS: dict[str, tuple[str, ...]] = {
    # Closed on operator decision D1 = candidate_only (ceg-known-gaps-01, #462): recalculations
    # stay unapplied DimensionWeightChange records; applying a candidate is not built.
    # The regressions the retired probe checked (no weight applied without an approved policy,
    # no boost_factor write) stay pinned by the unit tests below, outside any xfail.
    "feedback/convergence-loop.yaml": (
        "tests/integration/test_feedback_weight_governance.py::test_default_records_candidates_and_moves_no_weight",
        "tests/integration/test_feedback_weight_governance.py::test_unapplied_recalculation_is_not_repeated_by_the_next_outcome",
        "tests/integration/test_feedback_weight_governance.py::test_auto_apply_writes_the_weight_and_records_its_prior",
        "tests/integration/test_feedback_weight_governance.py::test_concurrent_applied_recalculations_never_record_a_stale_prior",
        "tests/unit/test_feedback_weight_governance.py::TestUnappliedCandidateByDefault::test_defaults",
        "tests/unit/test_feedback_weight_governance.py::TestUnappliedCandidateByDefault::test_recalculation_records_candidates_and_never_writes_the_weight",
        "tests/unit/test_feedback_weight_governance.py::TestBoostPropagationRetired::test_loop_writes_no_boost_factor_and_reports_not_applied",
    ),
    # Closed on operator decision D2 = A (ceg-known-gaps-01): Constellation.Gate#37 items 1-3,
    # evidenced by Gate main 1de18c4 (PR #38) and its CI run 46529344504, pinned in
    # tests/fixtures/gate_evidence/ceg_caller_policy_v1.json. Item 4 (root-registration
    # binding) stays in must_not_claim and release_ready stays false.
    "auth/rbac-policy.yaml": (
        "tests/unit/test_wave3_capabilities.py::TestResolveCapabilityEnforcement::test_read_only_tenant_cannot_create_resolution_edge",
        "tests/unit/test_rbac_required_proofs.py::TestWriteAuthorizedResolveInCorrectTenant::test_a_write_grant_naming_another_tenant_does_not_authorize",
        "tests/unit/test_node_app.py::test_prod_allowlist_refuses_enrich_before_dispatch",
        "tests/unit/test_node_app.py::test_prod_allowlist_admits_admin_but_admin_write_still_guards_it",
        "tests/unit/test_capability_tenant_binding.py::TestRevokeIsTenantBound::test_cross_tenant_revoke_is_refused_and_changes_nothing",
        "tests/contracts/test_rbac_gate_binding.py::test_advertised_actions_equal_the_gate_covered_set",
        "tests/contracts/test_rbac_gate_binding.py::test_admin_is_admitted_at_ingress_and_guarded_by_admin_write",
        "tests/contracts/test_rbac_gate_binding.py::test_enrich_is_refused_by_gate_and_by_prod_ingress",
    ),
}

ARCH = tuple(sorted(OPEN_GAPS))


# ── Probes for OPEN capabilities ───────────────────────────────────────────
#
# Every probe signals "still open" with AssertionError only; the xfail below is
# restricted to AssertionError so a broken probe (ImportError, TypeError, ...)
# fails CI instead of passing as an expected failure.


def _contract(path: str) -> dict[str, Any]:
    return yaml.safe_load((CONTRACTS_ROOT / path).read_text())


def _contract_flag_probe(path: str) -> Callable[[pytest.MonkeyPatch], Awaitable[None]]:
    """For a capability with no CEG-testable behaviour yet (tracked in OPEN_GAPS)."""

    async def probe(_: pytest.MonkeyPatch) -> None:
        d = _contract(path)
        assert d["status"] == "operational_verified", f"{path}: open, tracked in {OPEN_GAPS.get(path)}"
        assert d["operational_proof"]["observed_in_this_pack"] is True

    return probe


def _wire_engine(capabilities: list[Any], *, feedback_enabled: bool = False) -> MagicMock:
    """Wire engine.handlers to the synthetic orbital-logistics pack and a fake driver."""
    from engine.handlers import init_dependencies
    from engine.state import get_state
    from tests.fixtures.domain_contracts import synthetic_loader

    spec = synthetic_loader().load_domain("orbital-logistics")
    spec = spec.model_copy(
        update={
            "capabilities": capabilities,
            "feedbackloop": spec.feedbackloop.model_copy(update={"enabled": feedback_enabled}),
        }
    )

    async def _echo(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        # One row echoing the parameters, so any write path that reads back
        # its own keys sees them; the probe asserts handler behaviour only.
        parameters = kwargs.get("parameters") or (args[1] if len(args) > 1 else None) or {}
        return [{**parameters, "created": True}]

    driver = MagicMock()
    driver.execute_query = AsyncMock(side_effect=_echo)
    driver.execute_write = AsyncMock(side_effect=_echo)
    loader = MagicMock()
    loader.load_domain.return_value = spec
    loader.list_domains.return_value = ["orbital-logistics"]
    init_dependencies(driver, loader)
    get_state()._tenant_allowlist = {"orbital-logistics"}
    return driver


async def _probe_otel_trace_continuity(monkeypatch: pytest.MonkeyPatch) -> None:
    """otel-traces.yaml: no second root on either ingress path, and spans exist."""
    from constellation_node_sdk.runtime.execution import _invoke_handler  # dispatch the SDK uses

    import chassis.handler_registration as registration
    from engine.config.settings import settings
    from engine.packet.chassis_contract import inflate_ingress

    inbound = inflate_ingress(
        action="match", payload={}, tenant="orbital-logistics", trace_id="trace-probe-0001", source_node="gate"
    )
    for audit_enabled in (True, False):
        monkeypatch.setattr(settings, "ingress_packet_audit_enabled", audit_enabled)
        persisted: list[Any] = []

        async def _capture(request: Any, response: Any, _sink: list[Any] = persisted) -> None:
            _sink.append(request)

        async def _engine(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
            return {"ok": True}

        with patch.object(registration, "_persist", _capture):
            await _invoke_handler(registration._with_packet_audit("match", _engine), inbound)
        assert persisted[0].header.trace_id == "trace-probe-0001", (
            f"ingress_packet_audit_enabled={audit_enabled}: audited request started a new root trace"
        )
    # Span emission and export belong to Gate_SDK (Quantum-L9/Gate_SDK#75). The
    # importable opentelemetry-api (a fastapi dependency) proves nothing: the
    # wrapped handler must run inside a recording span.
    otel = importlib.import_module("opentelemetry.trace") if importlib.util.find_spec("opentelemetry") else None
    recording: list[bool] = []

    async def _span_engine(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        recording.append(otel is not None and otel.get_current_span().is_recording())
        return {"ok": True}

    async def _discard(request: Any, response: Any) -> None:
        return None

    with patch.object(registration, "_persist", _discard):
        await _invoke_handler(registration._with_packet_audit("match", _span_engine), inbound)
    assert recording == [True], "no OpenTelemetry span emission: the handler runs outside a recording span"


PROBES: dict[str, Callable[[pytest.MonkeyPatch], Awaitable[None]]] = {
    "eval/eval-pipeline.yaml": _contract_flag_probe("eval/eval-pipeline.yaml"),
    "eval/benchmarks.yaml": _contract_flag_probe("eval/benchmarks.yaml"),
    "observability/otel-traces.yaml": _probe_otel_trace_continuity,
    "observability/slo-definitions.yaml": _contract_flag_probe("observability/slo-definitions.yaml"),
}


# ── Lifecycle bookkeeping ──────────────────────────────────────────────────


def test_every_capability_is_in_exactly_one_lifecycle_state() -> None:
    assert set(OPEN_GAPS).isdisjoint(CLOSED_GAPS)
    assert set(OPEN_GAPS) | set(CLOSED_GAPS) == ALL_ARCH
    assert set(PROBES) == set(OPEN_GAPS), "an OPEN capability needs a probe; a CLOSED one must drop it"


@pytest.mark.parametrize("name", TOOLS)
def test_six_source_bound_schema_files_exist(name: str) -> None:
    p = CONTRACTS_ROOT / "agents/tool-schemas" / f"{name}.schema.json"
    s = json.loads(p.read_text())
    assert s["x-source-file"] == f"engine/handlers.py:handle_{name}"
    assert s["x-runtime-validator-applies-this-json-schema"] is False


@pytest.mark.parametrize("path", ARCH)
def test_architecture_doc_preserves_evidence_and_unverified_runtime_state(path: str) -> None:
    d = _contract(path)
    assert d["authority"] == "candidate_extracted_from_source"
    assert d["source_refs"]
    assert d["baseline"]["commit"]
    assert d["operational_proof"]["observed_in_this_pack"] is False
    assert d["operational_proof"]["runtime_test_receipt"] is None
    assert d["contract_status_is_not_runtime_status"] is True


@pytest.mark.parametrize("path", ARCH)
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="Open architectural capability: the probe asserts behaviour that does not exist yet",
)
async def test_operational_gap_remains_open_until_native_proof(path: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # XPASS means the behaviour landed: move the path to CLOSED_GAPS with its
    # real behaviour tests and an owner-admitted CI receipt. No placeholder receipts.
    await PROBES[path](monkeypatch)


_NODE_ID = re.compile(r"^(tests/[\w/]+\.py)::(?:(\w+)::)?(\w+)$")


def _defines_test(source: str, cls: str | None, func: str) -> bool:
    """True when the module defines ``func`` at module level, or inside class ``cls`` when named."""
    tree = ast.parse(source)
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    if cls is None:
        return any(isinstance(n, functions) and n.name == func for n in tree.body)
    return any(
        isinstance(n, ast.ClassDef)
        and n.name == cls
        and any(isinstance(b, functions) and b.name == func for b in n.body)
        for n in tree.body
    )


def _pr_fast_tests() -> tuple[str, ...]:
    """The literal PR_FAST_TESTS selection that `make test-fast` runs (Repo.mk)."""
    block = re.search(r"^PR_FAST_TESTS := \\\n((?:\t.*\n)+)", (REPO_ROOT / "Repo.mk").read_text(), re.M)
    assert block, "Repo.mk declares no PR_FAST_TESTS selection"
    return tuple(line.strip().rstrip("\\").strip() for line in block.group(1).splitlines())


_CEG_SELECTED = sorted(
    path
    for path in CLOSED_GAPS
    if "CEG_CI_run" in yaml.safe_load((CONTRACTS_ROOT / path).read_text())["operational_proof"]
)


@pytest.mark.parametrize("path", _CEG_SELECTED)
def test_closed_capability_receipt_tests_are_run_by_the_named_ceg_ci(path: str) -> None:
    """A closure citing a CEG CI run must name a selection that collects every CEG receipt test."""
    run = _contract(path)["operational_proof"]["CEG_CI_run"]
    assert isinstance(run["run_id"], int)
    assert run["run_id"] > 0
    assert re.fullmatch(r"[0-9a-f]{40}", run["head"])
    assert run["selection"] == "make test-fast"
    selection = _pr_fast_tests()
    for node_id in _contract(path)["operational_proof"]["runtime_test_receipt"]["tests"]:
        m = _NODE_ID.match(node_id)
        assert m, node_id
        module = m.group(1)
        assert any(module == s or module.startswith(f"{s}/") for s in selection), f"{node_id} not in PR_FAST_TESTS"
        source = (REPO_ROOT / module).read_text()
        assert re.search(r"^pytestmark = pytest\.mark\.unit$", source, re.M), (
            f"{node_id}: module is not unit-marked, so `make test-fast` (-m unit) does not run it"
        )
        # Every receipt node, not only the CLOSED_GAPS subset, must name a real test.
        assert _defines_test(source, m.group(2), m.group(3)), node_id


@pytest.mark.parametrize("path", sorted(CLOSED_GAPS))
def test_closed_capability_carries_ci_receipt_and_real_tests(path: str) -> None:
    d = _contract(path)
    proof = d["operational_proof"]
    assert d["status"] == "operational_verified"
    assert proof["observed_in_this_pack"] is True
    assert proof["CI_run_id"], "closure requires the CI run that executed the behaviour tests"
    receipt = proof["runtime_test_receipt"]
    assert receipt, "closure requires a runtime test receipt"
    assert set(CLOSED_GAPS[path]) <= set(receipt["tests"])
    for node_id in CLOSED_GAPS[path]:
        m = _NODE_ID.match(node_id)
        assert m, node_id
        source = (REPO_ROOT / m.group(1)).read_text()
        assert _defines_test(source, m.group(2), m.group(3)), node_id


def test_feedback_closure_rests_on_the_recorded_candidate_only_decision() -> None:
    """The convergence-loop closure is valid only under operator decision D1 (#462).

    Reverting the decision, or changing it away from candidate_only, must reopen the
    gap rather than leave a verified receipt standing on a decision that no longer holds.
    """
    from engine.config.settings import Settings, settings

    contract = _contract("feedback/convergence-loop.yaml")
    decision = contract["weight_governance"]["owner_decision"]
    assert decision["status"] == "decided"
    assert decision["decision"] == "candidate_only"
    assert settings.learned_weight_auto_apply_enabled is False, "candidate_only requires the default to stay off"
    assert Settings.model_fields["learned_weight_auto_apply_enabled"].default is False

    # WP5: a candidate can now be admitted, but only by an approval, behind a flag that
    # ships off, and only when it is evidence-backed. As shipped nothing is persisted.
    caveat = decision["caveat"]
    assert (
        "admission exists behind learned_weight_admission_enabled (default true since founder decision D2, 2026-12-31)"
        in caveat
    )
    assert "only for evidence-backed candidates" in caveat
    assert "apply_weight_proposal persists nothing" in caveat
    assert "never an automatic step" in caveat
    assert settings.learned_weight_admission_enabled is True, (
        "admission ships on by default (founder D2, 2026-12-31); auto-apply stays off"
    )
    assert Settings.model_fields["learned_weight_admission_enabled"].default is True
    flags = contract["activation"]["governance_flags"]
    assert flags["learned_weight_auto_apply_enabled"] is False
    assert flags["learned_weight_admission_enabled"] is True
    assert contract["observed"]["automatic_weight_admission_proven"] is False

    admission = contract["weight_governance"]["admission"]
    assert admission["status"] == "verified_local"
    assert "evidence_status value_lift" in admission["admissible"]
    assert "all or nothing" in admission["atomicity"]
    assert "not an authenticated identity" in admission["approver"]
    for path in (*admission["proof"]["unit"].split(", "), admission["proof"]["integration"]):
        assert (REPO_ROOT / path).is_file(), path


def test_security_gap_is_explicit_not_relabelled_ready() -> None:
    r = _contract("auth/rbac-policy.yaml")
    assert r["release_ready"] is False
    assert r["inconsistency"]["declared_permission"] == "sync:write"
    assert r["inconsistency"]["status"] == "source_remediated_local"
    statuses = {item["id"]: item["status"] for item in r["additional_inconsistencies"]}
    assert statuses["AUTH-CAPSET-02"] == "source_remediated_local"
    assert statuses["AUTH-DELEGATE-04"] == "verified_local"
    # Gate#37 items 1-3 are verified (D2 = A); root-registration binding is not, so the
    # capability is closed without becoming release ready.
    assert statuses["AUTH-GATE-03"] == "verified"
    assert (
        "root_delegation_has_been_safely_admitted_by_canonical_ingress"
        in r["policy_authority_boundary"]["must_not_claim"]
    )


def test_otel_trace_id_does_not_automatically_mean_otel_export() -> None:
    o = _contract("observability/otel-traces.yaml")
    assert o["observed"]["otel_span_emission_verified"] is False
    assert o["observed"]["exporter_config_verified"] is False
    assert o["observed"]["sdk_packet_reconstruction_can_create_new_trace_id"] is True
