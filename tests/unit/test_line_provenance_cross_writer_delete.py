"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, provenance, two-writer, witness]
owner: engine-team
status: active
--- /L9_META ---

l-p22-provenance-marker FACT witness (Cypher shape, no database).

With ``sync_provenance_precedence_enabled`` on and
``sync_writer_scoped_line_delete_enabled`` off, a target that declares
``line_provenance`` is not writer-scoped, so its line list is written by the
legacy stale-line delete (``engine/sync/generator.py``, the ``DELETE stale``
block of the childsync clauses). That delete matches stale lines by line
identity alone: it carries no provenance predicate, so either writer's line
list removes keyed lines the other writer wrote. The Neo4j witness is
``tests/integration/test_line_provenance_cross_writer_delete.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.sync.generator import SyncGenerator
from engine.sync.row_contract import SyncRowContract

pytestmark = [pytest.mark.unit, pytest.mark.finding("M-P22")]

PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "two_writer_packs"


@pytest.fixture
def spec() -> DomainSpec:
    return DomainPackLoader(config_path=str(PACKS)).load_domain("twowriter")


@pytest.fixture
def precedence_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", False)
    # Bypass only the admission refusal of the marker (its sole caller); the generator still
    # reads the writer-scoped flag from settings, so the Cypher is the configuration's own.
    monkeypatch.setattr("engine.sync.row_contract._writer_scoped_enabled", lambda: True)


def _stale_delete_block(cypher: str) -> list[str]:
    """The lines from the stale-line OPTIONAL MATCH through ``DELETE stale``."""
    lines = [line.strip() for line in cypher.splitlines()]  # the stale-write guard indents the body
    end = lines.index("DELETE stale")
    start = max(i for i in range(end) if lines[i].startswith("OPTIONAL MATCH") and "[stale:" in lines[i])
    return lines[start : end + 1]


def test_precedence_only_target_with_the_marker_is_not_writer_scoped(spec: DomainSpec, precedence_only: None) -> None:
    endpoint = spec.sync.endpoints[0]
    contract = SyncRowContract.from_spec(spec, endpoint)
    assert contract.declares_line_provenance
    assert contract.writer_scoped is False


def test_precedence_only_stale_line_delete_has_no_provenance_predicate(spec: DomainSpec, precedence_only: None) -> None:
    cypher = SyncGenerator(spec).generate_sync_query(spec.sync.endpoints[0], [])
    block = _stale_delete_block(cypher)
    # Matched by line identity only: nothing restricts the delete to the writer's own lines.
    assert any("stale.line_id IS NOT NULL" in line for line in block)
    assert not any("provenance" in line for line in block), block
    # The writer-scoped delete is not used.
    assert "line_provenance" not in "\n".join(block)
