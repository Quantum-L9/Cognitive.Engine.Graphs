"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, inference, feedback, gate, idempotency]
owner: engine-team
status: active
--- /L9_META ---

Lane l-obl-key: the graph-inference obligation key is what CEG sends as the
packet header ``idempotency_key``
(docs/campaigns/last-mile-11-30-26/lanes/l-obl-key.md). Real-Neo4j behaviour
lives in tests/integration/test_obligation_key_content.py.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest
from constellation_node_sdk.gate.client import GateClient
from constellation_node_sdk.gate.config import GateClientConfig

from engine.gate_egress import emit_graph_inference_result

if TYPE_CHECKING:
    from constellation_node_sdk import TransportPacket

pytestmark = pytest.mark.unit


class CapturingGateClient(GateClient):
    """The SDK's own client up to the wire: root packet built as in production, then captured."""

    def __init__(self) -> None:
        super().__init__(GateClientConfig(gate_url="http://gate.test", local_node="ceg"))
        self.packets: list[TransportPacket] = []

    async def send_to_gate(self, packet: TransportPacket) -> Any:
        self.packets.append(packet)
        response = MagicMock(header=MagicMock(packet_id="pkt", packet_type="response", correlation_id=None))
        response.payload = {"status": "accepted", "targets_queued": len(packet.payload["inference_outputs"])}
        return response


@pytest.mark.asyncio
async def test_the_obligation_key_is_the_packet_header_idempotency_key(monkeypatch: pytest.MonkeyPatch) -> None:
    client = CapturingGateClient()
    monkeypatch.setenv("GATE_URL", "http://gate.test")
    monkeypatch.setattr("engine.gate_egress.get_gate_client", lambda: client)
    key = "ceg:graph-inference:t1:Facility:f-1:0123456789abcdef01234567"
    finding = {"field": "region", "value": "Northeast", "confidence": 0.82, "rule": "r"}

    result = await emit_graph_inference_result(tenant="t1", entity_id="f-1", results=[finding], idempotency_key=key)

    [packet] = client.packets
    assert packet.header.idempotency_key == key
    assert result["idempotency_key"] == key
