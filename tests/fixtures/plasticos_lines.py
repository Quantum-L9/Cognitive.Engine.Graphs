"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, plasticos, line-specification]
owner: engine-team
status: active
--- /L9_META ---

PlasticOS facility rows as a line producer sends them to ``/v1/sync/facilities``.
"""

from __future__ import annotations

from typing import Any

# The specification a line carries since pack 1.8.0, with its declared types.
LINE_FACTS = {
    "form": "string",
    "mfi_min": "float",
    "mfi_max": "float",
    "density_min": "float",
    "density_max": "float",
}


def line(line_id: str, *, code: str = "HDPE", form: str | None = "REGRIND", **facts: float) -> dict[str, Any]:
    """One accepting line. An empty value is omitted, never sent as null or zero."""
    item: dict[str, Any] = {"line_id": line_id, "provenance": "observed", "code": code, "direction": "in", **facts}
    return item if form is None else {**item, "form": form}


def full_line(line_id: str) -> dict[str, Any]:
    """Every field a line producer can send on one line, each with the type it is sent in."""
    return {
        **line(line_id, mfi_min=0.3, mfi_max=8.0, density_min=0.941, density_max=0.965),
        # strings
        "polymer_type": "HDPE",
        "material_grade": "A",
        "quality_tier": "PRIME",
        "source_type": "POST_INDUSTRIAL",
        "filler_type": "TALC",
        "packaging_type": "GAYLORD",
        "capability_type": "EXTRUSION",
        "color_flexibility": "any",
        "origin_process_type": "blow_molding",
        "frequency": "monthly",
        # lists of codes
        "colors": ["NATURAL", "BLACK"],
        "attributes": ["CLEAN"],
        # a ticked box; an unticked one is omitted
        "previously_washed": True,
        "previously_pelletized": True,
        "has_metal": True,
        "is_metalized": True,
        "has_fr": True,
        "food_grade": True,
        "medical_grade": True,
        # numbers
        "mfi": 4.5,
        "density": 0.955,
        "moisture_pct": 0.5,
        "contamination_pct": 2.5,
        "filler_pct": 1.5,
        "quantity_per_load_lbs": 40000.0,
        "loads_per_month": 3,
        "avg_lot_size_lbs": 38000.0,
        "min_lot_size_lbs": 20000.0,
        "max_lot_size_lbs": 44000.0,
        "rate_lb_hr": 1500.0,
    }


def facility_row(site: int, lines: list[dict[str, Any]], *, version: int = 1, **properties: Any) -> dict[str, Any]:
    """One complete facility row: a property the producer has no value for is an explicit null."""
    row: dict[str, Any] = {
        "facility_id": f"res.partner:{site}",
        "sync_version": version,
        "line_provenance": "observed",
        "processed_polymers": lines,
    }
    values = {
        "name": f"Site {site}",
        "lat": None,
        "lon": None,
        "food_grade_certified": None,
        "contamination_tolerance": None,
        "capacity_tons_month": None,
        "approved_research_fields": None,
        **properties,
    }
    for name, value in values.items():
        row[name] = value
        row[f"{name}_provenance"] = "observed"
    return row
