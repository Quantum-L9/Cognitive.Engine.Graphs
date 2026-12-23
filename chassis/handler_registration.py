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

chassis/handler_registration.py
Registers engine.handlers.ACTION_HANDLERS with the constellation-node-sdk
handler registry, wrapping each handler with the PacketEnvelope audit side
effect that chassis/actions.py performs on the legacy path.

The audited request is the ingress TransportPacket the SDK hands the handler,
never a reconstruction: Gate owns its packet_id, trace_id, correlation_id and
lineage root, and the audited response derives from it (CEG-FIX-002).
    ``ingress_packet_audit_enabled=False`` restores the reconstructed request;
with ``trace_root_continuity_enabled`` (CEG #441) that reconstruction carries
the inbound packet's trace_id instead of a fresh uuid4 root. Every return
path stays packet-aware so the SDK dispatch form does not change with the flag.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import TYPE_CHECKING, Any

from constellation_node_sdk import register_handler

from engine import __version__
from engine.config.settings import settings
from engine.handlers import ACTION_HANDLERS
from engine.packet.actor_context import packet_actor
from engine.packet.chassis_contract import deflate_egress, inflate_ingress
from engine.packet.packet_store import get_packet_store
from engine.sync.writer_context import writer_node

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from constellation_node_sdk import TransportPacket

logger = logging.getLogger(__name__)

_ENGINE_VERSION = __version__  # CONTRACT-ENVELOPE: the one engine version source
_RESPONDING_NODE = "graph-engine"


async def _audit_cancelled_handler(request_packet: TransportPacket, start: float) -> None:
    """Record a cancelled handler call when the cancel-audit flag is on."""
    # The SDK cancels a handler that exceeds its timeout. CancelledError
    # is not an Exception, so without this branch the cancelled call
    # left no audit pair (RU-086). Record it, shielded from a second
    # cancellation (persist is bounded by the pool's command_timeout),
    # then always re-raise the cancellation.
    if not settings.packet_audit_on_cancel_enabled:
        return
    try:
        response_packet = deflate_egress(
            request=request_packet,
            engine_data={"error": "handler_cancelled"},
            status="failed",
            processing_ms=(time.time() - start) * 1000,
            engine_version=_ENGINE_VERSION,
            responding_node=_RESPONDING_NODE,
        )
        await asyncio.shield(_persist(request_packet, response_packet))
    # broad-except retained (#642): cancel-path audit persist; logged, the cancel is re-raised
    except Exception as audit_exc:
        logger.warning("Cancelled-handler audit failed (non-fatal): %s", audit_exc)


def _with_packet_audit(
    action: str,
    fn: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
) -> Callable[..., Awaitable[dict[str, Any]]]:
    """Wrap an engine handler so each call emits a request/response packet pair.

    With ``ingress_packet_audit_enabled`` the wrapper takes the SDK's
    packet-aware ``(tenant, payload, packet)`` form so the ingress packet itself
    is audited. Off, it keeps the two-parameter form and reconstructs the
    request. Parameters stay explicit either way: the SDK's ``_invoke_handler``
    dispatches on ``len(inspect.signature(handler).parameters)``, so ``*args``
    would silently reroute the call to the one-arg (packet) form. The engine
    handler keeps its ``(tenant, payload)`` contract.
    """

    async def audited(tenant: str, payload: dict[str, Any], request_packet: TransportPacket) -> dict[str, Any]:
        start = time.time()
        try:
            engine_data = await fn(tenant, payload)
            status = "success"
        except asyncio.CancelledError:
            await _audit_cancelled_handler(request_packet, start)
            raise
        # broad-except retained (#642): any engine handler failure; persists the failed audit pair, then re-raises
        except Exception:
            # Re-raise so the SDK builds a failure TransportPacket, but record
            # the failed pair first so the audit trail is not lossy.
            response_packet = deflate_egress(
                request=request_packet,
                engine_data={"error": "handler_failed"},
                status="failed",
                processing_ms=(time.time() - start) * 1000,
                engine_version=_ENGINE_VERSION,
                responding_node=_RESPONDING_NODE,
            )
            await _persist(request_packet, response_packet)
            raise

        response_packet = deflate_egress(
            request=request_packet,
            engine_data=engine_data,
            status=status,
            processing_ms=(time.time() - start) * 1000,
            engine_version=_ENGINE_VERSION,
            responding_node=_RESPONDING_NODE,
        )
        await _persist(request_packet, response_packet)
        return engine_data

    if settings.ingress_packet_audit_enabled:

        async def wrapped(tenant: str, payload: dict[str, Any], packet: TransportPacket) -> dict[str, Any]:
            # A1 (two-writer contract): the SDK-verified packet names the writer node
            # Gate attested; the engine reads it through its own context accessor.
            # The packet's actor is the actor_tenant its audit row is stored under; the
            # store scopes a read of this request's own rows by it (engine/packet/actor_context.py).
            with writer_node(packet.provenance.original_source_node), packet_actor(packet.tenant.actor):
                return await audited(tenant, payload, packet)

        wrapped.__name__ = f"{action}_with_packet_audit"
        return wrapped

    if settings.trace_root_continuity_enabled:

        async def continued(tenant: str, payload: dict[str, Any], packet: TransportPacket) -> dict[str, Any]:
            # Still a reconstruction, but on the inbound trace: CEG never
            # starts a second root (CEG #441). A packet with no trace has no
            # root to continue; the one assigned here is logged, not silent.
            trace_id = packet.header.trace_id
            if not trace_id:
                trace_id = str(uuid.uuid4())
                logger.warning("Inbound %s packet carries no trace_id; engine-assigned root %s", action, trace_id)
            request_packet = inflate_ingress(
                action=action,
                payload=payload,
                tenant=tenant,
                trace_id=trace_id,
                source_node="gate",
            )
            return await audited(tenant, payload, request_packet)

        continued.__name__ = f"{action}_with_packet_audit"
        return continued

    async def reconstructed(
        tenant: str,
        payload: dict[str, Any],
        packet: TransportPacket | None = None,
    ) -> dict[str, Any]:
        # Flag-off still reconstructs. The packet argument keeps every return
        # path on the SDK's 3-arg form so cancel tests and CodeQL agree.
        del packet
        request_packet = inflate_ingress(
            action=action,
            payload=payload,
            tenant=tenant,
            trace_id=str(uuid.uuid4()),
            source_node="gate",
        )
        return await audited(tenant, payload, request_packet)

    reconstructed.__name__ = f"{action}_with_packet_audit"
    return reconstructed


def _with_packet_log(
    action: str,
    fn: Callable[..., Awaitable[dict[str, Any]]],
) -> Callable[..., Awaitable[dict[str, Any]]]:
    """Log one line per packet the SDK hands a handler: its ids and the outcome.

    The ids are the ingress packet's own, whichever request the audit records, so
    one correlation id can be followed through this node. The payload, the tenant
    and any error text stay out of the line. The three explicit parameters are the
    SDK's packet-aware form (see ``_with_packet_audit``).
    """

    async def logged(tenant: str, payload: dict[str, Any], packet: TransportPacket) -> dict[str, Any]:
        outcome = "failed"
        try:
            result = await fn(tenant, payload, packet)
            outcome = "success"
            return result
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            logger.info(
                "inbound_packet_handled",
                extra={
                    "action": action,
                    "packet_id": str(packet.header.packet_id),
                    "correlation_id": packet.header.correlation_id,
                    "trace_id": packet.header.trace_id,
                    "outcome": outcome,
                },
            )

    logged.__name__ = f"{action}_with_packet_log"
    return logged


async def _persist(request: Any, response: Any) -> None:
    """Persist a packet pair; store failures are warnings, never fatal."""
    try:
        await get_packet_store().persist(request, response)
    # broad-except retained (#642): packet-store persist; any store failure is logged, never fatal
    except Exception as store_exc:
        logger.warning("PacketStore.persist failed (non-fatal): %s", store_exc)


def register_engine_handlers() -> None:
    """Register every action in ACTION_HANDLERS with the SDK registry."""
    for action, handler in ACTION_HANDLERS.items():
        register_handler(action, _with_packet_log(action, _with_packet_audit(action, handler)))
    logger.info(
        "SDK handler registry populated with %d actions: %s",
        len(ACTION_HANDLERS),
        ", ".join(ACTION_HANDLERS),
    )


__all__ = ["register_engine_handlers"]
