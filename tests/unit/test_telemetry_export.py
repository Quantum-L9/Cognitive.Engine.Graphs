"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, chassis, trace, dependencies]
owner: engine-team
status: active
--- /L9_META ---

A match reaches the deployment's trace collector as a step under Gate's step.

Every deployment names a collector (``OTEL_EXPORTER_OTLP_ENDPOINT``), and the Gate SDK records and sends
the spans. It does that only when its ``telemetry`` extra is installed; without it the service runs and
says once in its log that no span is recorded. The image installs what ``pyproject.toml`` declares, so
the extra has to stand there.

The node runs in a process of its own: OpenTelemetry holds one tracer provider per process, and one
started here would stay on for every later test.
"""

from __future__ import annotations

import gzip
import os
import subprocess
import sys
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from packaging.requirements import Requirement

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
TRACE = {"answered": "0af7651916cd43dd8448eb211c80319c", "failing": "4bf92f3577b34da6a3ce929d0e0e4736"}
GATE_SPAN = "b7ad6b7169203331"


def _serve_two_matches() -> None:
    """The child process: one CEG node, one match it answers and one that fails."""
    from constellation_node_sdk import NodeRuntimeConfig, create_node_app, register_handler
    from constellation_node_sdk.transport.packet import create_transport_packet
    from constellation_node_sdk.transport.provenance import RoutingProvenance
    from fastapi.testclient import TestClient

    from chassis.node_app import _install_gate_only_ingress

    async def match(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
        if payload["fail"]:
            msg = "a text no span may carry"
            raise ValueError(msg)
        return {"candidates": []}

    register_handler("match", match)
    config = NodeRuntimeConfig(
        environment="test",
        node_name="graph-engine",
        service_name="graph-engine",
        service_version="1.1.0",
        require_signature=False,
        enforce_gate_only_ingress=False,
        allowed_actions=("match",),
        max_attachments=0,
        max_attachment_size_bytes=0,
    )
    app = create_node_app(config=config, auto_register_with_gate=False)
    _install_gate_only_ingress(app, gate_node="gate")
    with TestClient(app) as client:
        for name, trace in TRACE.items():
            packet = create_transport_packet(
                action="match",
                payload={"fail": name == "failing"},
                tenant="orbital-logistics",
                source_node="gate",
                destination_node="graph-engine",
                reply_to="gate",
                provenance=RoutingProvenance(origin_kind="gate", requested_action="match", resolved_by_gate=True),
            )
            answer = client.post(
                "/v1/execute",
                json=packet.model_dump_json_dict(),
                headers={"traceparent": f"00-{trace}-{GATE_SPAN}-01"},
            )
            assert answer.status_code == 200, answer.text
            expected = "failure" if name == "failing" else "response"
            assert answer.json()["header"]["packet_type"] == expected


@pytest.fixture
def collector() -> Iterator[tuple[str, list[bytes]]]:
    received: list[bytes] = []

    class Collector(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append(gzip.decompress(body) if self.headers.get("Content-Encoding") == "gzip" else body)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_: object) -> None:
            """Keep the test output clean."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Collector)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", received
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _run_node(endpoint: str) -> None:
    environment = {name: value for name, value in os.environ.items() if not name.startswith(("OTEL_", "L9_"))}
    environment |= {
        "PYTHONPATH": str(ROOT),
        "NO_PROXY": "127.0.0.1",
        "OTEL_EXPORTER_OTLP_ENDPOINT": endpoint,
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
    }
    done = subprocess.run(  # noqa: S603 - this interpreter, this file
        [sys.executable, __file__], cwd=ROOT, env=environment, capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0, done.stderr[-3000:]


def test_matches_arrive_under_gates_step(collector: tuple[str, list[bytes]]) -> None:
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
    from opentelemetry.proto.trace.v1.trace_pb2 import Status

    endpoint, received = collector
    _run_node(endpoint)

    spans = {
        span.trace_id.hex(): span
        for body in received
        for resource in ExportTraceServiceRequest.FromString(body).resource_spans
        for scope in resource.scope_spans
        for span in scope.spans
    }
    assert set(TRACE.values()) <= set(spans), "no span arrived for a match"
    for name, trace in TRACE.items():
        assert spans[trace].name == "execute match"
        assert spans[trace].parent_span_id.hex() == GATE_SPAN
        assert (spans[trace].status.code == Status.STATUS_CODE_ERROR) is (name == "failing")
    assert b"a text no span may carry" not in b"".join(received)


def test_a_match_is_answered_when_no_collector_listens() -> None:
    _run_node("http://127.0.0.1:9")


def test_the_project_declares_the_extra() -> None:
    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    (sdk,) = [
        requirement
        for requirement in map(Requirement, manifest["project"]["dependencies"])
        if requirement.name == "constellation-node-sdk"
    ]
    assert "telemetry" in sdk.extras


if __name__ == "__main__":
    _serve_two_matches()
