"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, explanations, gr-3]
owner: engine-team
status: active
--- /L9_META ---

GR-3 on real Neo4j: with the flag off the S3 evaluation is byte-identical to its reproduction
record; with it on, a pack that declares no explanation catalog (l9-org) is byte-identical too.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.integration.test_l9_org_s3_evaluation import RECORD, _run, engine, w

pytestmark = pytest.mark.integration
__all__ = ["engine"]  # the fixture, imported for use here


@pytest.mark.parametrize("enabled", [False, True])
async def test_s3_record_reproduces(engine: Any, monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    from engine.config.settings import settings

    if enabled:
        monkeypatch.setattr(settings, "match_explanation_catalog_enabled", True)
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    evaluation = await _run("base")
    for direction in w.DIRECTIONS:
        assert w.sha256(evaluation[direction]) == record["result_sha256"][direction], direction
