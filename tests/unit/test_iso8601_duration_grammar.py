"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, contract, temporal]
owner: engine-team
status: active
--- /L9_META ---

A declared ``duration`` accepts exactly ISO 8601 durations (ceg-scoring-audit
L1-duration, ``iso8601_duration_strict_enabled``): P[nY][nM][nW][nD][T[nH][nM][nS]],
at least one component, T followed by a time component, no sign, uppercase
designators in order and at most once, ``.`` as the decimal mark with digits on
both sides, and a fraction only on the last component present. VERDICTS is the
shared contract with EIE (Enrichment.Inference.Engine#427), pinned verbatim.
FEATURE_GATES "ISO 8601 duration grammar".
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from neo4j.time import Duration

from engine.config.settings import settings
from engine.sync.row_contract import SyncRowContract
from tests.fixtures import typed_sync as fx

pytestmark = pytest.mark.unit

VERDICTS = {
    "P3D": True,
    "P1W": True,
    "PT1H30M": True,
    "P1Y2M3DT4H5M6S": True,
    "P0D": True,
    "PT36H": True,
    "P1W2D": True,
    "PT0.5S": True,
    "P1DT1H1M1.5S": True,
    "P1.5D": True,
    "PT1.5H": True,
    "P0.5Y": True,
    "P1Y2.5M": True,
    "P1DT1.5H": True,
    "P1.5Y2.5M": False,
    "P1.5Y2M": False,
    "P1.5DT1H": False,
    "PT1.5H30M": False,
    "PT1.5H0.5M": False,
    "P3DT": False,
    "P1Y2MT": False,
    "-P1D": False,
    "-PT1H": False,
    "P": False,
    "PT": False,
    "1D": False,
    "P1H": False,
    "PT1D": False,
    "p3d": False,
    "P1,5D": False,
    "P.5D": False,
    "P1.D": False,
    "P1D1D": False,
    "P1M1Y": False,
}

REFUSED = "row 0 service_window: expected duration, got string (not an ISO-8601 duration)"


def _contract() -> SyncRowContract:
    raw = fx.orbital_raw()
    fx.node_props(raw, "OrbitalDepot").append({"name": "service_window", "type": "duration"})
    spec = fx.spec(raw)
    return SyncRowContract.from_spec(spec, fx.endpoint(spec, fx.DEPOTS))


def _defects(iso: str) -> list[str]:
    return _contract().defects([{"depot_id": "d1", "service_window": iso}], refuse_undeclared=False)


def _projected(iso: str) -> object:
    return _contract().project([{"depot_id": "d1", "service_window": iso}])[0][0]["node"]["service_window"]


@pytest.fixture
def legacy_grammar() -> Iterator[None]:
    previous = settings.iso8601_duration_strict_enabled
    settings.iso8601_duration_strict_enabled = False
    try:
        yield
    finally:
        settings.iso8601_duration_strict_enabled = previous


def test_the_shared_table_has_thirty_four_cases() -> None:
    assert len(VERDICTS) == 34
    assert sum(VERDICTS.values()) == 14


@pytest.mark.parametrize(("iso", "accepted"), list(VERDICTS.items()), ids=list(VERDICTS))
def test_a_declared_duration_is_admitted_exactly_when_the_shared_table_says(iso: str, accepted: bool) -> None:
    assert settings.iso8601_duration_strict_enabled  # the default
    assert _defects(iso) == ([] if accepted else [REFUSED])


@pytest.mark.parametrize("iso", [iso for iso, accepted in VERDICTS.items() if accepted])
def test_every_accepted_duration_projects_to_a_driver_duration(iso: str) -> None:
    assert isinstance(_projected(iso), Duration)


@pytest.mark.parametrize(
    ("iso", "expected"),
    [
        ("P1W2D", Duration(days=9)),
        ("P1DT1H1M1.5S", Duration(days=1, seconds=3661.5)),
        ("PT0.5S", Duration(seconds=0.5)),
    ],
)
def test_weeks_with_days_and_fractional_seconds_keep_their_value(iso: str, expected: Duration) -> None:
    assert _projected(iso) == expected


@pytest.mark.usefixtures("legacy_grammar")
def test_with_the_flag_off_the_legacy_grammar_accepts_two_fractions() -> None:
    assert _defects("P1.5Y2.5M") == []
