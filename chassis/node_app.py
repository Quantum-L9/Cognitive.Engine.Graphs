"""
--- L9_META ---
l9_schema: 1
origin: chassis
engine: graph
layer: [api]
tags: [platform, chassis]
owner: platform-team
status: active
--- /L9_META ---

chassis/node_app.py
SDK-native chassis: builds the FastAPI app via constellation-node-sdk
create_node_app, with GraphLifecycle adapted to the SDK LifecycleHook.

Selected by L9_CHASSIS=sdk (see chassis/entrypoint.py). The legacy
chassis/chassis_app.py remains the default until parity tests pass.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import TYPE_CHECKING, Any, cast

from constellation_node_sdk import LifecycleHook as SdkLifecycleHook
from constellation_node_sdk import create_node_app
from fastapi.responses import JSONResponse

from chassis.handler_registration import register_engine_handlers
from chassis.health import HealthAggregator

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fastapi import FastAPI, Request
    from starlette.responses import Response, StreamingResponse

logger = logging.getLogger(__name__)

_EXECUTE_PATH = "/v1/execute"
_READY_PATH = "/v1/ready"
# One Neo4j probe may take this long, and its answer is reused for this long:
# a readiness poll never waits longer and never costs more than one round trip.
_NEO4J_PROBE_TIMEOUT_SECONDS = 2.0
_NEO4J_PROBE_TTL_SECONDS = 5.0


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


# `production` is listed although the pinned SDK refuses it: docker-compose.prod.yml
# sets L9_ENVIRONMENT=production, and the binding must not depend on L9_ENV=prod too.
_TRUST_REQUIRED_ENVIRONMENTS = frozenset({"staging", "prod", "production"})
_SYMMETRIC_ALGORITHM = "hmac-sha256"


def _gate_ingress_violation(
    body: dict[str, Any],
    gate_node: str,
    *,
    gate_key_ids: frozenset[str] | None = None,
    refuse_symmetric: bool = False,
) -> str | None:
    """Return a rejection reason if the packet is not Gate-authored, else None.

    NodeRuntimeConfig has no gate-only ingress field, so this is enforced here
    rather than by the SDK. Checks mirror the Gate's own dispatch-authority
    rules: origin_kind == "gate", resolved_by_gate, and source_node == gate.

    Those three are claims the signer chooses. GATE-KEY-01: with
    ``gate_key_ids`` the packet must also be signed under a Gate key id, so a
    peer whose key CEG verifies cannot claim Gate and hand a handler any
    tenant. The SDK then verifies the signature under that id. With
    ``refuse_symmetric`` an hmac-sha256 signature is refused: every verifier
    of a shared HMAC key can mint it, so it cannot prove Gate wrote the packet.
    """
    if gate_key_ids is not None:
        security = body.get("security")
        if not isinstance(security, dict):
            return "packet must carry security"
        key_id = str(security.get("signing_key_id") or "").strip()
        if key_id not in gate_key_ids:
            return f"security.signing_key_id {key_id!r} is not a Gate signing key"
        algorithm = str(security.get("signature_algorithm") or "").strip().lower()
        if refuse_symmetric and algorithm == _SYMMETRIC_ALGORITHM:
            return f"{_SYMMETRIC_ALGORITHM} cannot prove Gate authorship here; Gate must sign with ed25519"

    provenance = body.get("provenance")
    address = body.get("address")
    if not isinstance(provenance, dict) or not isinstance(address, dict):
        return "packet must carry provenance and address"

    origin_kind = str(provenance.get("origin_kind", "")).strip().lower()
    if origin_kind != "gate":
        return f"provenance.origin_kind must be 'gate', got {origin_kind!r}"

    if not provenance.get("resolved_by_gate", False):
        return "provenance.resolved_by_gate must be true"

    source_node = str(address.get("source_node", "")).strip().lower()
    if source_node != gate_node:
        return f"address.source_node must be {gate_node!r}, got {source_node!r}"

    return None


def _install_gate_only_ingress(
    app: FastAPI,
    *,
    gate_node: str,
    gate_key_ids: frozenset[str] | None = None,
    refuse_symmetric: bool = False,
) -> None:
    """Reject non-Gate-authored packets on /v1/execute before the SDK sees them."""

    @app.middleware("http")
    async def gate_only_ingress(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.method != "POST" or request.url.path != _EXECUTE_PATH:
            return await call_next(request)

        raw = await request.body()

        # BaseHTTPMiddleware consumes the request stream; replay it so the
        # SDK route can still parse the body.
        async def receive() -> dict[str, Any]:
            await asyncio.sleep(0)
            return {"type": "http.request", "body": raw, "more_body": False}

        # Documented Starlette workaround: BaseHTTPMiddleware has no public
        # API for replaying a consumed request stream.
        request._receive = receive

        try:
            body = json.loads(raw)
        except ValueError:
            # Malformed JSON is the SDK route's 400 to raise, not ours.
            return await call_next(request)

        if not isinstance(body, dict):
            return await call_next(request)

        reason = _gate_ingress_violation(
            body,
            gate_node,
            gate_key_ids=gate_key_ids,
            refuse_symmetric=refuse_symmetric,
        )
        if reason is not None:
            logger.warning("Gate-only ingress rejected packet: %s", reason)
            return JSONResponse(
                status_code=403,
                content={"detail": f"gate-only ingress: {reason}"},
            )

        return await call_next(request)


async def _ping_neo4j() -> bool:
    """One Bolt round trip on the engine's own driver; raises when Neo4j does not answer.

    Not ``GraphDriver.execute_query``: a poll must neither count toward the circuit
    breaker every tenant shares nor use up its half-open slots. The driver exists
    even when Neo4j was down at startup, so readiness recovers without a restart.
    """
    from engine.state import get_state

    await get_state().graph_driver.get_driver().verify_connectivity()
    return True


def _install_neo4j_readiness(
    app: FastAPI,
    *,
    ping: Callable[[], Awaitable[bool]] = _ping_neo4j,
    schema_ready: Callable[[], bool] = lambda: True,
) -> None:
    """Turn the SDK's ready answer into 503 while Neo4j or its schema is missing.

    ``schema_ready`` is False while the boot schema step is still owed: without
    its uniqueness constraints a sync could write duplicates. The SDK knows only
    its lifecycle and Gate participation. Any answer other than its 200 passes
    through, and ``/v1/health`` is untouched: it is the container's liveness
    probe, and a restart does not bring Neo4j back.
    """
    health = HealthAggregator(timeout_seconds=_NEO4J_PROBE_TIMEOUT_SECONDS)
    health.register("neo4j", ping)
    lock = asyncio.Lock()
    reachable = False
    expires_at = float("-inf")

    async def neo4j_reachable() -> bool:
        nonlocal reachable, expires_at
        async with lock:  # concurrent polls share one probe
            if time.monotonic() >= expires_at:
                reachable = (await health.check_one("neo4j")).healthy
                expires_at = time.monotonic() + _NEO4J_PROBE_TTL_SECONDS
            return reachable

    @app.middleware("http")
    async def neo4j_readiness(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        if request.url.path != _READY_PATH or response.status_code != 200:
            return response
        if not await neo4j_reachable():
            missing = {"neo4j": "unreachable"}
        elif not schema_ready():
            missing = {"schema": "not_initialised"}
        else:
            return response
        # call_next always returns a streaming response; read the SDK's body and add to it.
        chunks = [cast("bytes", chunk) async for chunk in cast("StreamingResponse", response).body_iterator]
        body = json.loads(b"".join(chunks))
        return JSONResponse(status_code=503, content={**body, "ready": False, **missing})


def _trust_required_environment() -> bool:
    """True for SDK staging/prod/production (``L9_ENVIRONMENT``) or engine prod (``L9_ENV``)."""
    from engine.config.settings import settings

    sdk_environment = os.environ.get("L9_ENVIRONMENT", "local").strip().lower()
    return sdk_environment in _TRUST_REQUIRED_ENVIRONMENTS or settings.l9_env == "prod"


def _gate_key_binding() -> tuple[frozenset[str] | None, bool]:
    """Resolve GATE-KEY-01: the Gate key ids /v1/execute accepts, and the HMAC refusal.

    ``L9_GATE_SIGNING_KEY_IDS`` names the key ids Gate signs with
    (comma-separated). In staging/prod it is required and hmac-sha256 is
    refused; startup fails rather than serving an ingress where any verified
    peer can claim Gate. Elsewhere an unset list leaves the claim-only check.
    ``gate_signing_key_binding_enabled`` off restores the claim-only check.
    """
    from engine.config.settings import settings

    if not settings.gate_signing_key_binding_enabled:
        logger.warning("Gate signing key binding DISABLED - /v1/execute trusts packet claims of Gate authorship")
        return None, False
    raw = os.environ.get("L9_GATE_SIGNING_KEY_IDS", "")
    key_ids = frozenset(part.strip() for part in raw.split(",") if part.strip())
    trust_required = _trust_required_environment()
    if not key_ids:
        if trust_required:
            msg = (
                "L9_GATE_SIGNING_KEY_IDS is required in staging/prod (GATE-KEY-01): without it any "
                "peer whose key CEG verifies can claim Gate authorship and choose the tenant"
            )
            raise RuntimeError(msg)
        logger.warning("L9_GATE_SIGNING_KEY_IDS unset - /v1/execute does not bind packets to a Gate key")
        return None, False
    return key_ids, trust_required


class SdkLifecycleAdapter(SdkLifecycleHook):
    """Adapt engine.boot.GraphLifecycle onto the SDK LifecycleHook ABC.

    GraphLifecycle subclasses the *legacy* chassis LifecycleHook. Both
    interfaces are startup/shutdown only, but they are unrelated classes,
    so the SDK requires an explicit adapter. Keeping the adapter here
    leaves engine/boot.py byte-identical during dual-run.
    """

    def __init__(self) -> None:
        from engine.boot import GraphLifecycle

        self._inner = GraphLifecycle()

    @property
    def schema_ready(self) -> bool:
        return self._inner.schema_ready

    async def startup(self) -> None:
        await self._inner.startup()

    async def shutdown(self) -> None:
        await self._inner.shutdown()


def create_app() -> FastAPI:
    """Build the SDK-native node app with engine handlers registered.

    With sdk_participation_enabled (the default) the SDK owns this node's Gate
    participation (L9-PARTICIPATION-01): it registers at startup from
    GATE_NODE_SPEC_PATH, re-registers every GATE_REREGISTRATION_INTERVAL_SECONDS
    so the node recovers after a Gate restart, and answers GET /v1/ready 503
    until Gate has accepted the node. Off leaves registration to CEG's loop.
    GET /v1/ready is also 503 while Neo4j does not answer or its schema is owed;
    L9_READINESS_REQUIRES_NEO4J=false restores the SDK's answer alone.
    """
    from engine.config.settings import settings

    register_engine_handlers()
    logger.info("Building SDK chassis app (L9_CHASSIS=sdk)")
    lifecycle = SdkLifecycleAdapter()
    app = create_node_app(
        lifecycle_hook=lifecycle,
        auto_register_with_gate=settings.sdk_participation_enabled,
    )

    if _env_bool("L9_READINESS_REQUIRES_NEO4J", default=True):
        _install_neo4j_readiness(app, schema_ready=lambda: lifecycle.schema_ready)

    if _env_bool("L9_ENFORCE_GATE_ONLY_INGRESS", default=True):
        gate_node = os.environ.get("L9_GATE_NODE_NAME", "gate").strip().lower()
        gate_key_ids, refuse_symmetric = _gate_key_binding()
        _install_gate_only_ingress(
            app,
            gate_node=gate_node,
            gate_key_ids=gate_key_ids,
            refuse_symmetric=refuse_symmetric,
        )
        logger.info("Gate-only ingress enforced (gate node: %s)", gate_node)
    else:
        logger.warning("Gate-only ingress DISABLED - /v1/execute accepts any packet origin")

    return app


__all__ = ["SdkLifecycleAdapter", "create_app"]
