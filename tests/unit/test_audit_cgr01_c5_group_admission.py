"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, parameter-groups, admission, audit]
owner: engine-team
status: active
--- /L9_META ---

Audit test (ADR-115): turning parameter groups on must not take a published pack out of service.

A published revision is always loaded under complete admission, which refuses a pack whose gates or
scores reference a parameter that nothing binds. A match binds a group's limit and plateau itself.
"""

from __future__ import annotations

import pytest

from engine.config import loader
from engine.config.settings import settings
from tests.unit.test_viability_parameter_groups import LIMIT, PLATEAU, _spec

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("groups_on", [False, True])
def test_complete_admission_knows_the_parameters_a_group_binds(
    monkeypatch: pytest.MonkeyPatch, groups_on: bool
) -> None:
    monkeypatch.setattr(settings, "match_parameter_groups_enabled", groups_on)
    defects = loader.admission_defects(_spec(), complete=True)
    assert [defect for defect in defects if LIMIT in defect or PLATEAU in defect] == []


@pytest.mark.parametrize("flag", ["scoring_admission_check_enabled", "admission_checks_full_match"])
def test_the_optional_admission_checks_know_them_too(monkeypatch: pytest.MonkeyPatch, flag: str) -> None:
    monkeypatch.setattr(settings, "match_parameter_groups_enabled", True)
    monkeypatch.setattr(settings, flag, True)
    defects = loader.admission_defects(_spec())
    assert [defect for defect in defects if LIMIT in defect or PLATEAU in defect] == []
