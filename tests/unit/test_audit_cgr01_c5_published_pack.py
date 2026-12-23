"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, plasticos, parameter-groups, admission, audit]
owner: engine-team
status: active
--- /L9_META ---

Audit test (ADR-115): the PlasticOS pack is admitted as a published revision with the distance limit on.
"""

from __future__ import annotations

import pytest

from engine.config.loader import validate_native_bytes
from engine.config.settings import settings
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("groups_on", [False, True])
def test_the_pack_passes_the_admission_a_published_revision_gets(
    monkeypatch: pytest.MonkeyPatch, groups_on: bool
) -> None:
    monkeypatch.setattr(settings, "match_parameter_groups_enabled", groups_on)
    data = (DESIGN_PACKS_ROOT / "plasticos" / "spec.yaml").read_bytes()
    assert validate_native_bytes(data, "plasticos", complete=True).domain.id == "plasticos"
