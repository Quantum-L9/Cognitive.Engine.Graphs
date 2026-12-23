"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, plasticos, edge-predicate, line-specification]
owner: engine-team
status: active
--- /L9_META ---

A match reads form, melt flow and density on the one capability line that accepts the polymer.

Rows go through ``handle_sync`` and requests through ``handle_match`` on a real Neo4j, over the
PlasticOS design pack (1.8.0).
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.fixtures.plasticos_lines import facility_row, full_line, line

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DIRECTION = "supply_opportunity_to_buyer_facility"


async def _sync(*rows: dict[str, Any]) -> dict[str, Any]:
    from engine.handlers import handle_sync

    return await handle_sync("plasticos", {"entity_type": "facilities", "batch": list(rows)})


async def _match(**query: Any) -> set[str]:
    from engine.handlers import handle_match

    result = await handle_match(
        "plasticos",
        {"query": {"polymer_type": "HDPE", **query}, "match_direction": DIRECTION, "top_n": 50},
    )
    return {row["candidate"]["name"] for row in result["candidates"]}


async def test_a_load_reaches_only_the_sites_whose_line_takes_it(design_pack_deps: None) -> None:
    """HDPE regrind at melt flow 0.3: the matching range and the unstated range, nothing else."""
    await _sync(
        facility_row(1, [line("11", mfi_min=0.3, mfi_max=0.8)], name="A"),
        facility_row(2, [line("21", mfi_min=4.0, mfi_max=8.0)], name="B"),
        facility_row(3, [line("31", form="FILM")], name="C"),
        facility_row(4, [line("41")], name="D"),
    )

    assert await _match(form="REGRIND", mfi=0.3) == {"A", "D"}
    # Both ends of a range are inside it.
    assert await _match(form="REGRIND", mfi=0.8) == {"A", "D"}
    assert await _match(form="REGRIND", mfi=8.0) == {"B", "D"}
    # A load that states no melt flow is not excluded on it.
    assert await _match(form="REGRIND") == {"A", "B", "D"}


async def test_two_lines_are_never_mixed_into_one_match(design_pack_deps: None) -> None:
    await _sync(
        # Each line fails one check; read together, form and both numbers would all be covered.
        facility_row(
            1,
            [
                line("11", form="REGRIND", mfi_min=4.0, mfi_max=8.0),
                line("12", form="FILM", mfi_min=0.3, mfi_max=0.8),
            ],
            name="form on one, melt flow on the other",
        ),
        facility_row(
            2,
            [
                line("21", mfi_min=0.3, mfi_max=0.8, density_min=0.91, density_max=0.93),
                line("22", mfi_min=4.0, mfi_max=8.0, density_min=0.94, density_max=0.97),
            ],
            name="melt flow on one, density on the other",
        ),
        facility_row(
            3,
            [line("31", code="PP", mfi_min=0.3, mfi_max=0.8), line("32", mfi_min=4.0, mfi_max=8.0)],
            name="polymer on one, melt flow on the other",
        ),
        facility_row(
            4,
            [{**line("41", mfi_min=0.3, mfi_max=0.8), "direction": "out"}, line("42", mfi_min=4.0, mfi_max=8.0)],
            name="direction on one, melt flow on the other",
        ),
        facility_row(5, [line("51", mfi_min=0.3, mfi_max=0.8, density_min=0.94, density_max=0.97)], name="one line"),
    )

    assert await _match(form="REGRIND", mfi=0.3, density=0.95) == {"one line"}


async def test_a_request_without_the_new_fields_matches_as_before(design_pack_deps: None) -> None:
    """A load that states no form excludes nobody on form; the polymer gate still wants a line with one."""
    await _sync(
        facility_row(1, [line("11")], name="regrind"),
        facility_row(2, [line("21", form="FILM", mfi_min=4.0, mfi_max=8.0)], name="film"),
        facility_row(3, [line("31", form=None)], name="no form"),
        facility_row(4, [line("41", code="PP")], name="other polymer"),
        # A row in the shape sent before the line facts existed.
        {
            "facility_id": "res.partner:5",
            "name": "earlier shape",
            "direction": "in",
            "form": "PELLET",
            "processed_polymers": [{"code": "HDPE", "line_id": "51"}],
        },
    )

    assert await _match() == {"regrind", "film", "earlier shape"}
    assert await _match(form=None, mfi=None, density=None) == {"regrind", "film", "earlier shape"}
    # A line without a form never answers a load that states one.
    assert await _match(form="REGRIND") == {"regrind"}


async def test_every_field_a_line_producer_sends_is_accepted_and_the_facts_are_stored(
    design_pack_deps: None, graph_driver: Any
) -> None:
    full = full_line("11")

    ack = await _sync(facility_row(1, [full], name="full", approved_research_fields="capacity_tons_month,name"))

    assert (ack["status"], ack["synced_count"]) == ("success", 1)
    [stored] = await graph_driver.execute_query(
        "MATCH (n:Facility {facility_id: 'res.partner:1'})-[rel:PROCESSES]->(:PolymerFamily {code: 'HDPE'}) "
        "RETURN properties(rel) AS line, n.approved_research_fields AS research",
        parameters={},
        database="plasticos",
    )
    facts = ("line_id", "direction", "form", "provenance", "mfi_min", "mfi_max", "density_min", "density_max")
    assert {name: stored["line"][name] for name in facts} == {name: full[name] for name in facts}
    assert stored["research"] == "capacity_tons_month,name"
    assert await _match(form="REGRIND", mfi=4.5, density=0.955) == {"full"}
