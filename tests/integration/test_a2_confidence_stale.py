"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, sync, two-writer, extensions, confidence]
owner: engine-team
status: active
--- /L9_META ---

Lane l-a2-conf-stale (master ruling M-XCONF-2, option A, CEG side, no wire change):
the missing half of FROZEN A2 (b) "confidence moves with its value". Whenever an
enriched write changes or re-writes X and carries no confidence, CEG removes the
stored one (``X_confidence`` for a declared X, ``xenr_X_confidence`` for a captured
X); a value kept by precedence, or an omitted X, leaves its confidence untouched.

Witnesses against main as it is, on testcontainers Neo4j 5.18 Enterprise, through
``handle_sync`` over the synthetic ``twowriter`` domain, with the two-writer flags
and ``sync_enriched_extension_capture_enabled`` on (when confidences are stored at
all). Declared X: ``title`` (node) and ``direction`` (line item); captured X:
``grade`` (node, ``xenr_grade``) and ``colour`` (line item, ``xenr_colour``).
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.test_extension_capture import (
    ENRICHED,
    OBSERVED,
    capture_deps,  # noqa: F401 - fixture
    capture_on,  # noqa: F401 - fixture
    eie,
    line,
    line_props,
    odoo,
    site_props,
    sync,
    two_writer_on,  # noqa: F401 - fixture
)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("capture_deps", "capture_on")]


# ── Declared X on the node (title / title_confidence) ─────────────────────────


@pytest.mark.asyncio
async def test_declared_1_a_new_enriched_value_without_confidence_removes_it(graph_driver: Any) -> None:
    await sync(eie("d1", 1, title="A", title_confidence=0.9))
    await sync(eie("d1", 2, title="B"))
    props = await site_props(graph_driver, "d1")
    assert props["title"] == "B"
    assert "title_confidence" not in props


@pytest.mark.asyncio
async def test_declared_2_the_same_value_resent_without_confidence_removes_it(graph_driver: Any) -> None:
    await sync(eie("d2", 1, title="A", title_confidence=0.9))
    await sync(eie("d2", 2, title="A"))
    props = await site_props(graph_driver, "d2")
    assert props["title"] == "A"
    assert "title_confidence" not in props


@pytest.mark.asyncio
async def test_declared_3_a_value_kept_by_precedence_keeps_its_confidence(graph_driver: Any) -> None:
    """Observed stored, enriched incoming: the value is kept, so nothing is written beside it.

    An observed value never carries a stored confidence (case 5 removes it), so the
    kept confidence is the absent one, and the enriched row's confidence is not written.
    """
    await sync(odoo("d3", 1, title="O"))
    await sync(eie("d3", 1, title="E", title_confidence=0.9))
    props = await site_props(graph_driver, "d3")
    assert (props["title"], props["title_provenance"]) == ("O", OBSERVED)
    assert "title_confidence" not in props
    # An enriched-held value kept against a null/omitted incoming keeps its confidence.
    await sync(eie("d3b", 1, title="E", title_confidence=0.9))
    await sync(eie("d3b", 2, title=None))
    props = await site_props(graph_driver, "d3b")
    assert (props["title"], props["title_confidence"]) == ("E", 0.9)


@pytest.mark.asyncio
async def test_declared_5_observed_replacing_enriched_removes_it(graph_driver: Any) -> None:
    await sync(eie("d5", 1, title="E", title_confidence=0.9))
    await sync(odoo("d5", 1, title="O"))
    props = await site_props(graph_driver, "d5")
    assert (props["title"], props["title_provenance"]) == ("O", OBSERVED)
    assert "title_confidence" not in props


@pytest.mark.asyncio
@pytest.mark.parametrize("writer", [ENRICHED, OBSERVED])
async def test_declared_6_an_omitted_value_leaves_its_confidence(graph_driver: Any, writer: str) -> None:
    await sync(eie("d6", 1, title="E", title_confidence=0.9))
    await sync(eie("d6", 2, capacity=5.0) if writer == ENRICHED else odoo("d6", 1, capacity=5.0))
    props = await site_props(graph_driver, "d6")
    assert (props["title"], props["title_confidence"]) == ("E", 0.9)


# ── Captured X on the node (xenr_grade / xenr_grade_confidence) ───────────────


@pytest.mark.asyncio
async def test_captured_1_a_new_enriched_value_without_confidence_removes_it(graph_driver: Any) -> None:
    await sync(eie("c1", 1, grade="A", grade_confidence=0.6))
    await sync(eie("c1", 2, grade="B"))
    props = await site_props(graph_driver, "c1")
    assert props["xenr_grade"] == "B"
    assert "xenr_grade_confidence" not in props


@pytest.mark.asyncio
async def test_captured_2_the_same_value_resent_without_confidence_removes_it(graph_driver: Any) -> None:
    await sync(eie("c2", 1, grade="A", grade_confidence=0.6))
    await sync(eie("c2", 2, grade="A"))
    props = await site_props(graph_driver, "c2")
    assert props["xenr_grade"] == "A"
    assert "xenr_grade_confidence" not in props


@pytest.mark.asyncio
async def test_captured_3_5_an_observed_row_never_touches_a_capture(graph_driver: Any) -> None:
    """Captured X has no observed writer: an observed row's undeclared keys are dropped, so it neither
    replaces nor keeps-by-precedence the capture; value and confidence stay."""
    await sync(eie("c3", 1, grade="A", grade_confidence=0.6))
    await sync(odoo("c3", 1, grade="O", grade_confidence=0.1))
    props = await site_props(graph_driver, "c3")
    assert (props["xenr_grade"], props["xenr_grade_confidence"]) == ("A", 0.6)


@pytest.mark.asyncio
async def test_captured_6_an_omitted_value_leaves_its_confidence(graph_driver: Any) -> None:
    await sync(eie("c6", 1, grade="A", grade_confidence=0.6))
    await sync(eie("c6", 2, title="T"))
    props = await site_props(graph_driver, "c6")
    assert (props["xenr_grade"], props["xenr_grade_confidence"]) == ("A", 0.6)


# ── Line items: declared direction / captured colour on the HANDLES edge ──────


@pytest.mark.asyncio
async def test_line_declared_1_2_a_rewrite_without_confidence_removes_it(graph_driver: Any) -> None:
    await sync(eie("l1", 1, [line("1", ENRICHED, direction="out", direction_confidence=0.5)]))
    await sync(eie("l1", 2, [line("1", ENRICHED, direction="in")]))  # (1) new value
    assert "direction_confidence" not in (await line_props(graph_driver, "l1"))["1"]
    await sync(eie("l2", 1, [line("1", ENRICHED, direction="out", direction_confidence=0.5)]))
    await sync(eie("l2", 2, [line("1", ENRICHED, direction="out")]))  # (2) same value
    assert "direction_confidence" not in (await line_props(graph_driver, "l2"))["1"]


@pytest.mark.asyncio
async def test_line_captured_1_2_a_rewrite_without_confidence_removes_it(graph_driver: Any) -> None:
    await sync(eie("l3", 1, [line("1", ENRICHED, direction="out", colour="red", colour_confidence=0.2)]))
    await sync(eie("l3", 2, [line("1", ENRICHED, direction="out", colour="blue")]))  # (1) new value
    one = (await line_props(graph_driver, "l3"))["1"]
    assert one["xenr_colour"] == "blue"
    assert "xenr_colour_confidence" not in one
    await sync(eie("l4", 1, [line("1", ENRICHED, direction="out", colour="red", colour_confidence=0.2)]))
    await sync(eie("l4", 2, [line("1", ENRICHED, direction="out", colour="red")]))  # (2) same value
    assert "xenr_colour_confidence" not in (await line_props(graph_driver, "l4"))["1"]
