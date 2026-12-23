"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [chassis, auth]
owner: engine-team
status: active
--- /L9_META ---

A tenant or capability refusal names itself in the failure packet.

A consumer decides whether to send a request again by comparing the packet's
``payload["error"]`` for equality. The whole app is booted, against a closed
Bolt port, and every request is a packet signed by Gate.
"""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from constellation_node_sdk import TransportPacket, clear_handlers
from constellation_node_sdk.security.signing import sign_transport_packet
from constellation_node_sdk.transport.packet import create_transport_packet
from constellation_node_sdk.transport.provenance import RoutingProvenance
from fastapi.testclient import TestClient

from engine.config.settings import settings
from engine.handlers import (
    CapabilityNotGrantedError,
    TenantNotAllowedError,
    ValidationError,
    _enforce_capability,
    _validate_tenant_access,
)
from engine.state import get_state
from tests.fixtures.domain_contracts import SYNTHETIC_DOMAINS_ROOT, synthetic_loader

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.unit

GATE_KEY_ID = "gate-key"
UNGRANTED = "orbital-logistics"  # allowlisted; its pack grants another subject only
GRANTED = "cheese-aging"  # allowlisted, with an explicit write grant
OUTSIDER = "outsider"  # not allowlisted


def _key_pair() -> tuple[str, str]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    encoding = serialization.Encoding.PEM
    return (
        private.private_bytes(encoding, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode(),
        private.public_key().public_bytes(encoding, serialization.PublicFormat.SubjectPublicKeyInfo).decode(),
    )


def _packs(root: Path) -> Path:
    """The neutral packs, each with one write grant; only GRANTED's names its own tenant."""
    shutil.copytree(SYNTHETIC_DOMAINS_ROOT, root)
    for tenant, subject in ((UNGRANTED, "another-subject"), (GRANTED, GRANTED)):
        path = root / tenant / "spec.yaml"
        pack = yaml.safe_load(path.read_text())
        pack["capabilities"] = [{"name": "writers", "actions": ["sync:write"], "allowed_subjects": [subject]}]
        path.write_text(yaml.safe_dump(pack, sort_keys=False))
    return root


class _Gate:
    """Sends Gate-signed packets to the booted app and reads its answer as a packet."""

    def __init__(self, client: TestClient, private_key: str) -> None:
        self._client = client
        self._private_key = private_key

    def execute(self, action: str, tenant: str, payload: dict[str, Any]) -> TransportPacket:
        packet = create_transport_packet(
            action=action,
            payload=payload,
            tenant=tenant,
            source_node="gate",
            destination_node="graph-engine",
            reply_to="gate",
            provenance=RoutingProvenance(
                origin_kind="gate", requested_action=action, resolved_by_gate=True, route_kind="external_ingress"
            ),
        )
        signed = sign_transport_packet(packet, key=self._private_key, key_id=GATE_KEY_ID, algorithm="ed25519")
        response = self._client.post("/v1/execute", json=signed.model_dump_json_dict())
        assert response.status_code == 200, response.text
        return TransportPacket.model_validate(response.json())


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[_Gate]:
    from constellation_node_sdk.runtime.config import get_runtime_config

    from chassis.node_app import create_app

    gate_private, gate_public = _key_pair()
    node_private, _ = _key_pair()
    monkeypatch.delenv("GATE_URL", raising=False)
    for name, value in {
        "L9_ENVIRONMENT": "test",
        "L9_NODE_NAME": "graph-engine",
        "L9_REQUIRE_SIGNATURE": "true",
        "L9_SIGNING_ALGORITHM": "ed25519",
        "L9_SIGNING_PRIVATE_KEY": node_private,
        "L9_SIGNING_KEY_ID": "graph-engine-key",
        "L9_VERIFYING_KEYS_JSON": json.dumps({GATE_KEY_ID: gate_public}),
        "L9_GATE_SIGNING_KEY_IDS": GATE_KEY_ID,
        "L9_ALLOWED_ACTIONS": "match,sync,outcomes",
        "TENANT_ALLOWLIST": f"{UNGRANTED},{GRANTED}",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(settings, "l9_env", "staging")  # a deployed environment: grants are enforced
    monkeypatch.setattr(settings, "neo4j_uri", "bolt://127.0.0.1:1")
    monkeypatch.setattr(settings, "domains_root", _packs(tmp_path / "domains"))
    monkeypatch.setattr(settings, "gds_enabled", False)
    get_runtime_config.cache_clear()
    clear_handlers()
    try:
        with TestClient(create_app()) as client:
            yield _Gate(client, gate_private)
    finally:
        clear_handlers()
        get_runtime_config.cache_clear()
        get_state().reset()


def _sync() -> dict[str, Any]:
    return {"entity_type": "aging-caves", "batch": [{"cave_id": "cave-1"}]}


def _assert_refusal(packet: TransportPacket, code: str, message: str) -> None:
    assert packet.header.packet_type == "failure"
    assert packet.payload == {
        "status": "failed",
        "error": code,
        "message": message,
        "packet_id": packet.payload["packet_id"],
    }


@pytest.mark.parametrize("action", ["match", "sync", "outcomes"])
def test_a_tenant_that_is_not_allowed_is_told_so(gate: _Gate, action: str) -> None:
    packet = gate.execute(action, OUTSIDER, _sync())
    _assert_refusal(
        packet,
        "TenantNotAllowedError",
        f"Action '{action}' refused: the requesting tenant is not on this node's tenant allowlist",
    )


@pytest.mark.parametrize("action", ["sync", "outcomes"])
def test_a_tenant_without_the_write_grant_is_told_so(gate: _Gate, action: str) -> None:
    payload = _sync() if action == "sync" else {"match_id": "m-1", "candidate_id": "c-1", "outcome": "success"}
    _assert_refusal(
        gate.execute(action, UNGRANTED, payload),
        "CapabilityNotGrantedError",
        f"Action '{action}' refused: the tenant's domain pack does not grant it 'sync:write'",
    )


def test_a_transient_failure_carries_neither_name(gate: _Gate) -> None:
    """Neo4j is down: the allowed, granted tenant gets past both checks and the write fails."""
    packet = gate.execute("sync", GRANTED, _sync())
    assert packet.header.packet_type == "failure"
    assert packet.payload["error"] == "ExecutionError"
    assert packet.payload["message"] == "ExecutionError"


# ── The two checks, called directly ─────────────────────────────────────────


@pytest.fixture
def deployed(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    monkeypatch.setattr(settings, "l9_env", "prod")
    yield monkeypatch
    get_state().reset()


def test_a_missing_allowlist_in_production_is_a_tenant_refusal(deployed: pytest.MonkeyPatch) -> None:
    get_state()._tenant_allowlist = None
    with pytest.raises(TenantNotAllowedError) as refused:
        _validate_tenant_access("acme", "sync")
    assert refused.value.problem == {
        "code": "TenantNotAllowedError",
        "message": "Action 'sync' refused: this node has no tenant allowlist configured",
    }


def test_capability_checks_switched_off_in_production_is_a_capability_refusal(deployed: pytest.MonkeyPatch) -> None:
    deployed.setattr(settings, "capability_auth_enabled", False)
    with pytest.raises(CapabilityNotGrantedError) as refused:
        _enforce_capability("acme", "sync", synthetic_loader().load_domain(GRANTED))
    assert refused.value.problem == {
        "code": "CapabilityNotGrantedError",
        "message": "Action 'sync' refused: capability checks are switched off on this node, so nothing is granted",
    }


def test_the_refusals_stay_validation_errors_and_leave_the_others_alone(deployed: pytest.MonkeyPatch) -> None:
    """The base decides the legacy HTTP status (422) and every ``except ValidationError``."""
    from chassis.actions import _http_status_hint
    from engine.handlers import EngineError

    get_state()._tenant_allowlist = {"acme"}
    with pytest.raises(ValidationError) as refused:
        _validate_tenant_access("outsider", "sync")
    text = "Tenant 'outsider' not in authorized allowlist"
    assert str(refused.value) == text
    assert _http_status_hint(refused.value, EngineError) == {"http_status": 422, "http_detail": text}
    assert not hasattr(ValidationError("x", action="sync", tenant="acme"), "problem")
