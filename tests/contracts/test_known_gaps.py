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
    "feedback/convergence-loop.yaml": "Quantum-L9/Cognitive.Engine.Graphs#462 (owner decision on learned_weight_auto_apply_enabled + CI receipt)",
    "observability/otel-traces.yaml": "Quantum-L9/Cognitive.Engine.Graphs#441, Quantum-L9/Gate_SDK#75",
    "observability/slo-definitions.yaml": "Quantum-L9/Cognitive.Engine.Graphs#441, Quantum-L9/Gate_SDK#75",
    "auth/rbac-policy.yaml": "Quantum-L9/Constellation.Gate#37 (Gate caller-policy evidence; CEG side verified by CAP-TENANT-01)",
}

# path -> behaviour test node ids ("tests/...py::Class::test" or "tests/...py::test")
# that the contract's runtime_test_receipt must list.
CLOSED_GAPS: dict[str, tuple[str, ...]] = {}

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


async def _probe_feedback_convergence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remaining blocking item: owner admission of the weight-governance policy (#462).

    Replay identity, partial-outcome truth and tenant scoping are proven
    (convergence-loop.yaml ``partial_proof``). CEG-462 landed the mechanism: by
    default a recalculation is an append-only, unapplied DimensionWeightChange
    record and DimensionWeight.weight is not written; the stage that wrote the
    unread ``boost_factor`` is off. Those defaults are checked here first and
    pinned outside this xfail by tests/unit/test_feedback_weight_governance.py.
    Still open: the operator's decision on ``learned_weight_auto_apply_enabled``
    and a CI receipt; the probe passes only once the contract records both.
    """
    from engine.config.settings import settings
    from engine.feedback.convergence import ConvergenceLoop
    from tests.fixtures.domain_contracts import synthetic_loader

    spec = synthetic_loader().load_domain("orbital-logistics")
    fl = spec.feedbackloop
    spec = spec.model_copy(
        update={
            "feedbackloop": fl.model_copy(
                update={"enabled": True, "signal_weights": fl.signal_weights.model_copy(update={"enabled": True})}
            )
        }
    )
    cyphers: list[str] = []

    async def _driver(cypher: str, parameters: dict[str, Any] | None = None, **_: Any) -> list[dict[str, Any]]:
        cyphers.append(cypher)
        if "AS new_outcomes" in cypher:
            return [{"new_outcomes": 1000}]
        if "AS dim_total" in cypher:
            return [{"dim_total": 10, "dim_wins": 9}]
        if "AS total" in cypher:
            return [{"total": 20, "wins": 10}]
        return [{"dimension": (parameters or {}).get("dimension")}]

    driver = MagicMock()
    driver.execute_query = AsyncMock(side_effect=_driver)
    metadata = await ConvergenceLoop(driver, spec).on_outcome_recorded(
        {"outcome_id": "probe-1", "candidate_id": "c-probe", "outcome": "success"}
    )
    if settings.learned_weight_auto_apply_enabled is False:
        if metadata["weights_applied"] or any(re.search(r"SET\s+dw\.weight\b", c) for c in cyphers):
            msg = "the convergence loop applied recalculated weights with no approved policy"
            raise RuntimeError(msg)  # a regression, not the open gap: fail CI, never xfail
    if any("boost_factor" in c for c in cyphers) and not settings.feedback_boost_propagation_enabled:
        msg = "the retired propagation stage wrote boost_factor"
        raise RuntimeError(msg)

    governance = _contract("feedback/convergence-loop.yaml")["weight_governance"]
    assert governance["owner_decision"]["status"] == "decided", (
        "weight-recalculation policy awaits the operator decision (issue #462, Decision 1)"
    )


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
    "feedback/convergence-loop.yaml": _probe_feedback_convergence,
    "observability/otel-traces.yaml": _probe_otel_trace_continuity,
    "observability/slo-definitions.yaml": _contract_flag_probe("observability/slo-definitions.yaml"),
    # CEG-side revoke/audit binding is proven (tests/unit/test_capability_tenant_binding.py);
    # what remains is Gate caller-policy evidence, outside this repository.
    "auth/rbac-policy.yaml": _contract_flag_probe("auth/rbac-policy.yaml"),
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
        if m.group(2):
            assert re.search(rf"^class {m.group(2)}\b", source, re.M), node_id
        assert re.search(rf"^\s*(async )?def {m.group(3)}\b", source, re.M), node_id


def test_security_gap_is_explicit_not_relabelled_ready() -> None:
    r = _contract("auth/rbac-policy.yaml")
    assert r["release_ready"] is False
    assert r["inconsistency"]["declared_permission"] == "sync:write"
    assert r["inconsistency"]["status"] == "source_remediated_local"
    statuses = {item["id"]: item["status"] for item in r["additional_inconsistencies"]}
    assert statuses["AUTH-CAPSET-02"] == "source_remediated_local"
    assert statuses["AUTH-DELEGATE-04"] == "verified_local"
    assert statuses["AUTH-GATE-03"] == "unverified"


def test_otel_trace_id_does_not_automatically_mean_otel_export() -> None:
    o = _contract("observability/otel-traces.yaml")
    assert o["observed"]["otel_span_emission_verified"] is False
    assert o["observed"]["exporter_config_verified"] is False
    assert o["observed"]["sdk_packet_reconstruction_can_create_new_trace_id"] is True
