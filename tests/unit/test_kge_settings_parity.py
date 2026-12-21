"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, kge, settings]
owner: engine-team
status: active
--- /L9_META ---

KGE-027 / TRC-11: one KGE configuration, stated the same everywhere.

The engine settings are the only KGE settings (the chassis copy carried
``kge_embedding_dim = 300`` with no reader). ``.env.template`` must match the
engine defaults and the domain-pack default, and keep KGE parked.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from chassis.auth import settings as chassis_settings
from engine.config.schema import KGESpec
from engine.config.settings import Settings

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


def _template() -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in (REPO / ".env.template").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def test_engine_settings_are_the_only_kge_settings() -> None:
    fields = set(chassis_settings.Settings.model_fields)
    assert not {name for name in fields if name.startswith("kge_")}


def test_embedding_dim_agrees_across_settings_schema_and_template() -> None:
    engine_dim = Settings.model_fields["kge_embedding_dim"].default
    assert engine_dim == KGESpec().embeddingdim
    assert int(_template()["KGE_EMBEDDING_DIM"]) == engine_dim


@pytest.mark.parametrize(
    ("env", "field"),
    [
        ("KGE_ENABLED", "kge_enabled"),
        ("PARKED_SUBSYSTEMS_ENABLED", "parked_subsystems_enabled"),
        ("KGE_DIMENSION_ADMISSION_GATE_ENABLED", "kge_dimension_admission_gate_enabled"),
    ],
)
def test_template_switches_match_engine_defaults(env: str, field: str) -> None:
    default = Settings.model_fields[field].default
    assert _template()[env].lower() == str(default).lower()


def test_template_keeps_kge_parked() -> None:
    template = _template()
    assert template["KGE_ENABLED"] == "false"
    assert template["PARKED_SUBSYSTEMS_ENABLED"] == "false"
