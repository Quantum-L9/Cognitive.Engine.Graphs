"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [packet]
tags: [packet-store, tenancy, context]
owner: engine-team
status: active
--- /L9_META ---

The packet actor of the request being handled.

The SDK calls an engine handler with ``packet.tenant.org_id`` as ``tenant``,
while ``PacketStore.persist`` stores the ingress packet under
``actor_tenant = packet.tenant.actor``. For a Gate-routed packet the two differ
whenever Gate names an actor other than the organization, so a read of the
handler's own stored rows keyed by ``tenant`` alone finds nothing. The chassis
binds the SDK-verified ingress packet's actor here before it calls the handler
(whose ``(tenant, payload)`` signature stays unchanged); the store reads it back
to scope a read or an update by ``actor_tenant = actor AND org_id = tenant``.

The engine sees one string, or ``None`` when no packet actor was bound (the
reconstructed-request path, where actor and organization are the same value).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_PACKET_ACTOR: ContextVar[str | None] = ContextVar("ceg_packet_actor", default=None)


def current_packet_actor() -> str | None:
    """The ingress packet's ``tenant.actor`` bound for this request, else ``None``."""
    return _PACKET_ACTOR.get()


@contextmanager
def packet_actor(actor: str | None) -> Iterator[None]:
    """Bind ``actor`` as the ingress packet's actor for the duration of one handler call."""
    token = _PACKET_ACTOR.set(actor.strip() if isinstance(actor, str) and actor.strip() else None)
    try:
        yield
    finally:
        _PACKET_ACTOR.reset(token)


__all__ = ["current_packet_actor", "packet_actor"]
