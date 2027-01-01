"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, plasticos, parameter-groups, native-publication]
owner: engine-team
status: active
--- /L9_META ---

The PlasticOS pack as it is served in production: published with ``tools/publish_domain_pack.py``
into a store, loaded from there with its receipt, and matched.

A published revision is loaded under complete admission, which the design-pack tests do not use. A
pack it withholds takes the whole domain out of service.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tools.publish_domain_pack import publish_pack

pytestmark = pytest.mark.unit

DIRECTION = "supply_opportunity_to_buyer_facility"
QUERY = {"polymer_type": "HDPE", "lat": 35.0, "lon": -80.0, "quantity_per_load_lbs": 12000.0}


def _publish(tmp_path: Path) -> Path:
    """A store holding the pack's own bytes; only the version gains the stage a publication needs."""
    data = (DESIGN_PACKS_ROOT / "plasticos" / "spec.yaml").read_bytes()
    reviewed = data.replace(b"\n  version: 1.11.1\n", b"\n  version: 1.11.1-reviewed\n")
    assert reviewed != data
    spec = tmp_path / "input" / "plasticos" / "spec.yaml"
    spec.parent.mkdir(parents=True)
    spec.write_bytes(reviewed)
    publish_pack(
        spec,
        tmp_path / "store",
        tenant_id="plasticos",
        reviewed_by="Test Reviewer",
        approval_ref="test-only:approval",
        reviewed_input_sha256=hashlib.sha256(reviewed).hexdigest(),
    )
    return tmp_path / "store"


def _match(store: Path) -> tuple[str, dict[str, Any], dict[str, Any]]:
    from engine.handlers import handle_match, init_dependencies
    from engine.state import get_state

    calls: list[tuple[str, dict[str, Any]]] = []

    class Driver:
        async def execute_query(self, cypher: str, parameters: dict[str, Any], database: str) -> list[Any]:
            calls.append((cypher, parameters))
            return []

    get_state().reset()
    init_dependencies(Driver(), DomainPackLoader(str(store)))
    try:
        payload = {"query": QUERY, "match_direction": DIRECTION, "top_n": 5}
        response = asyncio.run(handle_match("plasticos", payload))
    finally:
        get_state().reset()
    return *calls[0], response


@pytest.mark.parametrize("extra", [None, "scoring_admission_check_enabled", "admission_checks_full_match"])
@pytest.mark.parametrize("groups_on", [False, True])
def test_the_published_pack_loads_and_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, groups_on: bool, extra: str | None
) -> None:
    """Published while the switch is off, as an operator does, then served with it off or on."""
    store = _publish(tmp_path)
    monkeypatch.setattr(settings, "domain_pack_receipts_enabled", True)
    monkeypatch.setattr(settings, "match_parameter_groups_enabled", groups_on)
    # Founder decision D1 (2026-12-31): feedback ships on, so the match first reads learned
    # DimensionWeights and calls[0] is that read, not the match statement. Pin it off so this
    # test keeps asserting the published pack's match Cypher and parameter-group behaviour.
    monkeypatch.setattr(settings, "feedback_enabled", False)
    if extra is not None:
        monkeypatch.setattr(settings, extra, True)

    spec = DomainPackLoader(str(store)).load_domain("plasticos")
    assert spec.domain.version == "1.11.1-reviewed"

    cypher, parameters, response = _match(store)
    assert ("pg_viability_limit" in cypher) is groups_on
    if groups_on:
        assert parameters["pg_viability_limit"] == pytest.approx(200 * 1609.344)
        assert response["parameter_groups"]["viability"]["outcome"] == "defaulted"
    else:
        assert "pg_viability_limit" not in parameters
        assert "parameter_groups" not in response


def test_the_pack_can_be_published_while_the_switch_is_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "match_parameter_groups_enabled", True)
    assert (_publish(tmp_path) / "plasticos" / "current.json").exists()


def test_every_parameter_the_served_match_names_is_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What the database would refuse: a ``$name`` in the statement without a value."""
    import re

    store = _publish(tmp_path)
    monkeypatch.setattr(settings, "domain_pack_receipts_enabled", True)
    monkeypatch.setattr(settings, "match_parameter_groups_enabled", True)
    monkeypatch.setattr(settings, "feedback_enabled", False)  # D1 ships it on; see above.
    cypher, parameters, _response = _match(store)
    assert set(re.findall(r"\$([A-Za-z_]\w*)", cypher)) <= set(parameters)
