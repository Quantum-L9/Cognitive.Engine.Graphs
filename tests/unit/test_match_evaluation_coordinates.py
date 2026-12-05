"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, match, l9-org, ceg-domain-neutral-dogfood, gap-4]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD GAP-4: a match response carries its evaluation coordinates.

Evidence: docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4-RESULT.md
("GAP-4 limitation"): ``query_id`` is minted per call and ``scoring_meta.weights_used`` is
``{}``, so a result cannot be reproduced or proven from the response alone and a spec swap
between calls is undetectable.

Under ``match_evaluation_coordinates_enabled`` the response names the served spec revision,
reports the weights actually applied in ``scoring_meta.weights_used``, and carries a
deterministic ``evaluation_id`` over (tenant, spec digest, normalized request) beside the
per-call ``query_id``. Off: the response is the response this handler returned before.

Fixture: the S1 l9-org design pack (tests/fixtures/design_packs/l9-org/), served by the real
``DomainPackLoader`` in plain mode. The graph driver is a fake that returns fixed rows.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from engine.config import loader as loader_module
from engine.config.loader import DomainPackLoader
from engine.config.settings import settings
from engine.handlers import handle_match, init_dependencies
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

TENANT = "l9-org"
DIRECTION = "executable_now"
FLAG = "match_evaluation_coordinates_enabled"
PACK = DESIGN_PACKS_ROOT / TENANT
VOLATILE = ("query_id", "execution_time_ms")

ROWS: list[dict[str, Any]] = [
    {"candidate": {"intervention_id": "C0"}, "score": 0.25},
    {"candidate": {"intervention_id": "C2"}, "score": 0.1667},
]


class _FixedRowsDriver:
    """Returns the same rows for every query; records nothing about the caller."""

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        return [{**row, "candidate": dict(row["candidate"])} for row in ROWS]


@pytest.fixture(autouse=True)
def _plain_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loader_module.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(loader_module.settings, "l9_env", "dev")


def _wire(root: Path) -> DomainPackLoader:
    loader = DomainPackLoader(str(root))
    init_dependencies(_FixedRowsDriver(), loader)  # type: ignore[arg-type]
    return loader


def _pack_root(tmp_path: Path, name: str, *, edit: str | None = None) -> Path:
    root = tmp_path / name
    shutil.copytree(PACK, root / TENANT)
    if edit is not None:
        spec = root / TENANT / "spec.yaml"
        spec.write_bytes(spec.read_bytes() + edit.encode())
    return root


def _payload() -> dict[str, Any]:
    """The recorded S3 request (lanes/S3/REPRODUCTION.json `requests.executable_now`)."""
    return {"query": {"objective_id": "OBJ-1"}, "match_direction": DIRECTION, "top_n": 10}


def _spec_digest(root: Path) -> str:
    return "sha256:" + hashlib.sha256((root / TENANT / "spec.yaml").read_bytes()).hexdigest()


def _declared_weights() -> dict[str, float]:
    """Spec default weight per dimension that scores the direction (no request override)."""
    raw = yaml.safe_load((PACK / "spec.yaml").read_text(encoding="utf-8"))
    return {
        d["name"]: float(d["defaultweight"])
        for d in raw["scoring"]["dimensions"]
        if not d.get("matchdirections") or DIRECTION in d["matchdirections"]
    }


# The flag-off response of this request on origin/main before GAP-4 (volatile keys removed),
# serialized with json.dumps defaults. Captured from that tree, not from this change.
BASELINE_OFF = (
    '{"status": "success", "candidates": [{"candidate": {"intervention_id": "C0"}, "score": 0.25, '
    '"confidence_flag": [], "eligible": true, "rank": 1, "score_scale": "0_to_1", "failed_gates": [], '
    '"feature_contributions": [], "missing_evidence": ["downstream_reach", "readiness", "effort_efficiency"]}, '
    '{"candidate": {"intervention_id": "C2"}, "score": 0.1667, "confidence_flag": [], "eligible": true, '
    '"rank": 2, "score_scale": "0_to_1", "failed_gates": [], "feature_contributions": [], '
    '"missing_evidence": ["downstream_reach", "readiness", "effort_efficiency"]}], '
    '"match_direction": "executable_now", "direction": "executable_now", "total_candidates": 2, '
    '"scoring_meta": {"weights_used": {}, "normalization_applied": false, "raw_max": 0.25, "raw_min": 0.1667}, '
    '"pareto": {"front_size": 2, "total_candidates": 2, "non_dominated_ids": ["C0", "C2"], "dimension_names": []}}'
)
BASELINE_KEYS = [
    "status",
    "candidates",
    "query_id",
    "match_direction",
    "direction",
    "total_candidates",
    "execution_time_ms",
    "scoring_meta",
    "pareto",
]


async def test_flag_off_response_is_byte_identical(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Off: the response serializes to the same bytes the handler produced before GAP-4."""
    monkeypatch.setattr(settings, FLAG, False)
    loader = _wire(_pack_root(tmp_path, "off"))
    calls: list[str] = []
    original = loader.load_domain_revision

    def _spy(domain_id: str) -> Any:
        calls.append(domain_id)
        return original(domain_id)

    monkeypatch.setattr(loader, "load_domain_revision", _spy)
    response = await handle_match(TENANT, _payload())

    assert list(response) == BASELINE_KEYS
    assert re.fullmatch(r"q_[0-9a-f]{12}", response["query_id"])
    stable = {k: v for k, v in response.items() if k not in VOLATILE}
    assert json.dumps(stable) == BASELINE_OFF
    assert calls == [], "flag off must keep the load_domain path"


async def test_flag_on_response_carries_its_evaluation_coordinates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    root = _pack_root(tmp_path, "on")
    loader = _wire(root)
    response = await handle_match(TENANT, _payload())

    _spec, served = loader.load_domain_revision(TENANT)
    evaluation = response["evaluation"]
    assert evaluation["served_revision"] == dict(served)
    assert evaluation["served_revision"]["version"] == "0.1.0-proposed"
    assert evaluation["spec_digest"] == _spec_digest(root)
    assert re.fullmatch(r"e_[0-9a-f]{64}", evaluation["evaluation_id"])
    # The per-call id is kept and keeps its meaning.
    assert re.fullmatch(r"q_[0-9a-f]{12}", response["query_id"])
    assert response["query_id"] != evaluation["evaluation_id"]

    weights_used = response["scoring_meta"]["weights_used"]
    assert weights_used, "GAP-4: weights_used must name the weights scoring applied, not {}"
    assert weights_used == _declared_weights()


async def test_flag_on_weights_used_follows_a_request_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    _wire(_pack_root(tmp_path, "override"))
    raw = yaml.safe_load((PACK / "spec.yaml").read_text(encoding="utf-8"))
    dim = next(
        d for d in raw["scoring"]["dimensions"] if not d.get("matchdirections") or DIRECTION in d["matchdirections"]
    )
    response = await handle_match(TENANT, {**_payload(), "weights": {dim["weightkey"]: 0.1}})
    weights_used = response["scoring_meta"]["weights_used"]
    assert weights_used[dim["name"]] == pytest.approx(0.1)
    assert weights_used == {**_declared_weights(), dim["name"]: weights_used[dim["name"]]}


async def test_evaluation_id_is_stable_across_identical_calls(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    _wire(_pack_root(tmp_path, "stable"))
    first = await handle_match(TENANT, _payload())
    second = await handle_match(TENANT, _payload())
    assert first["evaluation"] == second["evaluation"]
    assert first["query_id"] != second["query_id"]


async def test_evaluation_id_changes_with_the_request(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, FLAG, True)
    _wire(_pack_root(tmp_path, "request"))
    base = await handle_match(TENANT, _payload())
    other = await handle_match(TENANT, {**_payload(), "top_n": 3})
    assert base["evaluation"]["spec_digest"] == other["evaluation"]["spec_digest"]
    assert base["evaluation"]["evaluation_id"] != other["evaluation"]["evaluation_id"]


async def test_evaluation_id_changes_when_the_spec_digest_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A spec swap between two otherwise identical calls is visible in the response."""
    monkeypatch.setattr(settings, FLAG, True)
    original_root = _pack_root(tmp_path, "original")
    swapped_root = _pack_root(tmp_path, "swapped", edit="\n# gap-4: same semantics, different bytes\n")

    _wire(original_root)
    original = await handle_match(TENANT, _payload())
    _wire(swapped_root)
    swapped = await handle_match(TENANT, _payload())

    assert original["evaluation"]["spec_digest"] == _spec_digest(original_root)
    assert swapped["evaluation"]["spec_digest"] == _spec_digest(swapped_root)
    assert original["evaluation"]["spec_digest"] != swapped["evaluation"]["spec_digest"]
    assert original["evaluation"]["evaluation_id"] != swapped["evaluation"]["evaluation_id"]
    # Same request, same applied weights: only the spec revision moved.
    assert original["scoring_meta"]["weights_used"] == swapped["scoring_meta"]["weights_used"]
