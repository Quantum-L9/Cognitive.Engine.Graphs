"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [sync, provenance, two-writer, context]
owner: engine-team
status: active
--- /L9_META ---

The verified writer node of the request being handled (FROZEN two-writer
contract v1, addendum A1, Gate decision DG2 = C).

Gate keeps the sync payload opaque and attests the caller only through the
``provenance.original_source_node`` of the packet it re-signs. The chassis reads
that node from the SDK-verified ingress packet and binds it here before it calls
the engine handler, whose ``(tenant, payload)`` signature stays unchanged; the
sync admission reads it back and checks each row's ``line_provenance`` against
``settings.sync_writer_node_provenance``. Nothing here imports the transport:
the engine sees one string, or ``None`` when no verified node was bound.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_WRITER_NODE: ContextVar[str | None] = ContextVar("ceg_sync_writer_node", default=None)


def current_writer_node() -> str | None:
    """The verified ``original_source_node`` bound for this request, else ``None``."""
    return _WRITER_NODE.get()


@contextmanager
def writer_node(node: str | None) -> Iterator[None]:
    """Bind ``node`` as the verified writer for the duration of one handler call."""
    token = _WRITER_NODE.set(node.strip() if isinstance(node, str) and node.strip() else None)
    try:
        yield
    finally:
        _WRITER_NODE.reset(token)


__all__ = ["current_writer_node", "writer_node"]
