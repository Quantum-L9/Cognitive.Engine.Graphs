"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, chassis, trace]
owner: engine-team
status: active
--- /L9_META ---

CEG #441 (operator decision D4): CEG never starts a second root trace.

``trace_root_continuity_enabled`` (default on) keeps the inbound trace on both
SDK audit paths and on the legacy ``/v1/execute`` route. Off restores the uuid4
roots exactly. These are hard regression tests, not the strict-xfail known-gap
probe: span emission stays an open gap, root continuity does not.
"""

from __future__ import annotations

import re
from typing import Any
from unittest.mock import patch

import pytest
from constellation_node_sdk.runtime.execution import _invoke_handler  # the SDK's dispatch
from fastapi import FastAPI
from fastapi.testclient import TestClient

import chassis.handler_registration as registration
from chassis.chassis_app import ChassisSettings, LifecycleHook, create_app
from engine.config.settings import settings
from engine.packet.chassis_contract import inflate_ingress

pytestmark = pytest.mark.unit

_INBOUND_TRACE = "trace-continuity-0001"
_MINTED = re.compile(r"^trace_[0-9a-f]{12}$")


def test_flag_defaults_on() -> None:
    from engine.config.settings import Settings

    assert Settings.model_fields["trace_root_continuity_enabled"].default is True


# ── SDK audit wrapper ─────────────────────────────────────────────────────


async def _audited_request_trace(monkeypatch: pytest.MonkeyPatch, *, audit: bool, continuity: bool) -> str:
    monkeypatch.setattr(settings, "ingress_packet_audit_enabled", audit)
    monkeypatch.setattr(settings, "trace_root_continuity_enabled", continuity)
    inbound = inflate_ingress(
        action="match", payload={}, tenant="orbital-logistics", trace_id=_INBOUND_TRACE, source_node="gate"
    )
    persisted: list[Any] = []

    async def _capture(request: Any, response: Any) -> None:
        persisted.append((request, response))

    async def _engine(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "tenant": tenant}

    with patch.object(registration, "_persist", _capture):
        result = await _invoke_handler(registration._with_packet_audit("match", _engine), inbound)

    assert result == {"ok": True, "tenant": "orbital-logistics"}
    assert len(persisted) == 1
    request, response = persisted[0]
    assert response.header.trace_id == request.header.trace_id, "the response derives from the audited request"
    return str(request.header.trace_id)


@pytest.mark.parametrize("audit", [True, False])
async def test_inbound_trace_survives_ingress(monkeypatch: pytest.MonkeyPatch, audit: bool) -> None:
    assert await _audited_request_trace(monkeypatch, audit=audit, continuity=True) == _INBOUND_TRACE


async def test_audited_ingress_packet_is_independent_of_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    # The packet-aware path never reconstructed; the flag only governs the reconstruction.
    assert await _audited_request_trace(monkeypatch, audit=True, continuity=False) == _INBOUND_TRACE


async def test_flag_off_restores_the_reconstructed_uuid4_root(monkeypatch: pytest.MonkeyPatch) -> None:
    trace = await _audited_request_trace(monkeypatch, audit=False, continuity=False)
    assert trace != _INBOUND_TRACE
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}", trace)


async def test_traceless_packet_gets_a_logged_root(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(settings, "ingress_packet_audit_enabled", False)
    monkeypatch.setattr(settings, "trace_root_continuity_enabled", True)
    persisted: list[Any] = []

    async def _capture(request: Any, response: Any) -> None:
        persisted.append(request)

    async def _engine(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {}

    traceless = SimpleNamespace(header=SimpleNamespace(trace_id=None))
    with patch.object(registration, "_persist", _capture), caplog.at_level("WARNING"):
        await registration._with_packet_audit("match", _engine)("t1", {}, traceless)
    assigned = persisted[0].header.trace_id
    assert assigned
    assert f"engine-assigned root {assigned}" in caplog.text


@pytest.mark.parametrize("continuity", [True, False])
def test_reconstructed_wrapper_dispatch_form(monkeypatch: pytest.MonkeyPatch, continuity: bool) -> None:
    import inspect

    monkeypatch.setattr(settings, "ingress_packet_audit_enabled", False)
    monkeypatch.setattr(settings, "trace_root_continuity_enabled", continuity)

    async def _engine(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {}

    wrapped = registration._with_packet_audit("match", _engine)
    # Every return path stays packet-aware: the SDK hands over the packet, and
    # flag-off still reconstructs rather than auditing that ingress packet.
    assert len(inspect.signature(wrapped).parameters) == 3
    assert wrapped.__name__ == "match_with_packet_audit"


# ── Legacy /v1/execute route ──────────────────────────────────────────────


class _RecordingHook(LifecycleHook):
    def __init__(self) -> None:
        self.trace_ids: list[str] = []
        self.error: Exception | None = None

    async def startup(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    async def execute(self, action: str, payload: dict, tenant: str, trace_id: str) -> dict:
        self.trace_ids.append(trace_id)
        if self.error is not None:
            raise self.error
        return {"status": "success", "action": action, "tenant": tenant, "data": {}, "meta": {"trace_id": trace_id}}


@pytest.fixture
def hook() -> _RecordingHook:
    return _RecordingHook()


@pytest.fixture
def client(hook: _RecordingHook) -> TestClient:
    return TestClient(create_app(lifecycle_hook=hook, settings=ChassisSettings(cors_origins=[])))


def _post(client: TestClient, body_trace: str | None = None, headers: dict[str, str] | None = None) -> Any:
    body: dict[str, Any] = {"action": "match", "tenant": "t1", "payload": {}}
    if body_trace is not None:
        body["trace_id"] = body_trace
    # By route name: this is the node's own ingress under test, not a dispatch.
    app = client.app
    assert isinstance(app, FastAPI)
    return client.post(app.url_path_for("execute"), json=body, headers=headers or {})


_TRACEPARENT_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
_TRACEPARENT = f"00-{_TRACEPARENT_ID}-00f067aa0ba902b7-01"


@pytest.mark.parametrize(
    ("body_trace", "headers", "expected"),
    [
        ("trace-body", {"X-Trace-ID": "trace-header", "traceparent": _TRACEPARENT}, "trace-body"),
        (None, {"X-Trace-ID": "trace-header", "traceparent": _TRACEPARENT}, "trace-header"),
        (None, {"traceparent": _TRACEPARENT}, _TRACEPARENT_ID),
    ],
)
def test_legacy_route_propagates_caller_correlation(
    client: TestClient, hook: _RecordingHook, body_trace: str | None, headers: dict[str, str], expected: str
) -> None:
    response = _post(client, body_trace, headers)
    assert response.status_code == 200
    assert hook.trace_ids == [expected]
    assert response.headers["X-Trace-ID"] == expected
    assert response.json()["meta"]["trace_id"] == expected


@pytest.mark.parametrize(
    "traceparent",
    [
        "garbage",
        f"00-{'0' * 32}-00f067aa0ba902b7-01",  # all-zero trace-id is invalid (W3C)
        f"00-{_TRACEPARENT_ID.upper()}-00f067aa0ba902b7-01",  # upper-case hex is invalid (W3C)
        f"ff-{_TRACEPARENT_ID}-00f067aa0ba902b7-01",  # version ff is invalid (W3C)
        f"00-{_TRACEPARENT_ID}-{'0' * 16}-01",  # all-zero parent-id is invalid (W3C)
        f"00-{_TRACEPARENT_ID}-00f067aa0ba902b7-01-extra",  # version 00 has exactly four fields
    ],
)
def test_malformed_traceparent_is_not_propagated(client: TestClient, hook: _RecordingHook, traceparent: str) -> None:
    response = _post(client, headers={"traceparent": traceparent})
    assert response.status_code == 200
    assert _MINTED.fullmatch(hook.trace_ids[0])


def test_no_caller_correlation_assigns_one_root_and_returns_it(client: TestClient, hook: _RecordingHook) -> None:
    response = _post(client)
    assert response.status_code == 200
    (assigned,) = hook.trace_ids
    assert _MINTED.fullmatch(assigned)
    # Not silent: the caller receives the one root the engine executed under.
    assert response.headers["X-Trace-ID"] == assigned
    assert response.json()["meta"]["trace_id"] == assigned


def test_flag_off_restores_legacy_route(
    monkeypatch: pytest.MonkeyPatch, client: TestClient, hook: _RecordingHook
) -> None:
    monkeypatch.setattr(settings, "trace_root_continuity_enabled", False)
    body = _post(client, "trace-body", {"X-Trace-ID": "trace-header"})
    header_only = _post(client, headers={"X-Trace-ID": "trace-header", "traceparent": _TRACEPARENT})
    assert hook.trace_ids[0] == "trace-body"
    # Off ignores header correlation and mints, as before CEG #441.
    assert _MINTED.fullmatch(hook.trace_ids[1])
    assert "X-Trace-ID" not in body.headers
    assert "X-Trace-ID" not in header_only.headers


@pytest.mark.parametrize(("error", "status"), [(ValueError("bad action"), 400), (RuntimeError("boom"), 500)])
def test_error_response_carries_the_trace(
    client: TestClient, hook: _RecordingHook, error: Exception, status: int
) -> None:
    hook.error = error
    response = _post(client, headers={"X-Trace-ID": "trace-header"})
    assert response.status_code == status
    # The error response is built from the HTTPException; it must still name the root.
    assert response.headers["X-Trace-ID"] == "trace-header"


def test_flag_off_error_response_has_no_trace_header(
    monkeypatch: pytest.MonkeyPatch, client: TestClient, hook: _RecordingHook
) -> None:
    monkeypatch.setattr(settings, "trace_root_continuity_enabled", False)
    hook.error = ValueError("bad action")
    response = _post(client, "trace-body")
    assert response.status_code == 400
    assert "X-Trace-ID" not in response.headers


@pytest.mark.parametrize(
    "body_trace", ["trace-東京", "trace-\r\nX-Injected: 1", " trace-padded", "trace-padded ", "t" * 257]
)
def test_body_trace_that_is_not_a_header_value_is_not_echoed(
    client: TestClient, hook: _RecordingHook, body_trace: str
) -> None:
    # Caller text: it still reaches the hook unchanged, but is never written
    # into a response header (non-Latin-1 fails encoding; CR/LF splits it).
    response = _post(client, body_trace)
    assert response.status_code == 200
    assert hook.trace_ids == [body_trace]
    assert "X-Trace-ID" not in response.headers
    assert "X-Injected" not in response.headers


def test_tenant_rejection_carries_the_trace(hook: _RecordingHook) -> None:
    app = create_app(lifecycle_hook=hook, settings=ChassisSettings(cors_origins=[]))

    @app.middleware("http")
    async def _token_claims(request: Any, call_next: Any) -> Any:
        request.state.allowed_tenants = ["acme"]  # stands in for BearerAuthMiddleware's decoded claim
        return await call_next(request)

    response = _post(TestClient(app), headers={"X-Trace-ID": "trace-header"})  # tenant t1, not acme
    assert response.status_code == 403
    assert response.headers["X-Trace-ID"] == "trace-header"
    assert hook.trace_ids == [], "tenant enforcement still runs before the engine"


def test_body_trace_at_the_echo_cap_is_echoed(client: TestClient, hook: _RecordingHook) -> None:
    trace = "t" * 256
    response = _post(client, trace)
    assert response.status_code == 200
    assert response.headers["X-Trace-ID"] == trace


@pytest.mark.parametrize(
    "traceparent",
    [
        f"01-{_TRACEPARENT_ID}-00f067aa0ba902b7-01-extension",  # higher version: extra fields ignored (W3C)
        f"01-{_TRACEPARENT_ID}-00f067aa0ba902b7-01",
    ],
)
def test_higher_version_traceparent_is_propagated(client: TestClient, hook: _RecordingHook, traceparent: str) -> None:
    response = _post(client, headers={"traceparent": traceparent})
    assert response.status_code == 200
    assert hook.trace_ids == [_TRACEPARENT_ID]


def test_cors_exposes_the_trace_header(hook: _RecordingHook) -> None:
    app = create_app(lifecycle_hook=hook, settings=ChassisSettings(cors_origins=["https://app.example"]))
    response = _post(TestClient(app), headers={"Origin": "https://app.example", "X-Trace-ID": "trace-header"})
    assert response.headers["X-Trace-ID"] == "trace-header"
    assert "x-trace-id" in response.headers["access-control-expose-headers"].lower()
