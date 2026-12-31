"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, l9-facts, releases, audit, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

Audit criteria for lane DIX-REL-2 on a real graph: a release or a target that ended is not read as current.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.l9_facts.releases import synthetic as syn
from tests.integration.test_l9_facts_releases import _ask, _load, folder, graph  # noqa: F401
from tools import lower_deployment_receipts as lowering

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DEPLOYED_AT, NEWEST = "2031-01-06T12:00:00Z", "2031-01-09T00:00:00Z"


def _deployed_110(root: Path) -> syn.Recorder:
    """1.1.0 was listed at the commit C110, and that commit was deployed."""
    recorder = syn.Recorder(root).profile("a" * 40, "2031-01-01T09:00:00Z")
    return recorder.listing("2031-01-06T00:00:00Z", syn.V110).artifact(syn.receipt(syn.C110, DEPLOYED_AT))


async def test_a_deployed_commit_that_its_moved_tag_no_longer_names_is_reported(
    graph: Any,  # noqa: F811
    folder: Callable[[str], Path],  # noqa: F811
) -> None:
    """Criterion 6. The newest listing is complete and names another commit for the tag, so no release holds C110."""
    moved = syn.release("v1.1.0", syn.C120, syn.V110["published_at"])
    await _load(_deployed_110(folder("run")).listing(NEWEST, moved).index())
    answer = await _ask(graph)
    assert {row["commit_sha"]: row["status"] for row in answer["released"]} == {
        syn.C110: "retired",
        syn.C120: "confirmed",
    }
    assert lowering.differences(**answer) != []


async def test_a_deployed_commit_whose_release_was_removed_is_reported(
    graph: Any,  # noqa: F811
    folder: Callable[[str], Path],  # noqa: F811
) -> None:
    """Criterion 6. The newest listing is complete and holds no release at all."""
    await _load(_deployed_110(folder("run")).listing(NEWEST).index())
    answer = await _ask(graph)
    assert [row["status"] for row in answer["released"]] == ["retired"]
    assert lowering.differences(**answer) != []


async def test_a_newer_profile_ends_the_targets_of_the_product_it_no_longer_names(
    graph: Any,  # noqa: F811
    folder: Callable[[str], Path],  # noqa: F811
) -> None:
    """A profile is read whole, so the repository's newer one ends every target it does not declare."""
    recorder = syn.Recorder(folder("run")).profile("a" * 40, "2031-01-01T09:00:00Z")
    recorder.profile("b" * 40, "2031-01-02T09:00:00Z")
    path = recorder.root / recorder.entries[1]["path"]
    path.write_text(path.read_text(encoding="utf-8").replace(f"id: {syn.PRODUCT}", "id: renamed"), encoding="utf-8")
    await _load(recorder.index())
    assert [row["status"] for row in (await _ask(graph))["declared"]] != ["confirmed"]


async def test_a_partial_listing_does_not_prove_that_no_release_matches(
    graph: Any,  # noqa: F811
    folder: Callable[[str], Path],  # noqa: F811
) -> None:
    """The lane document: no_matching_release needs a complete listing. No other test holds a partial one."""
    recorder = syn.Recorder(folder("run")).profile("a" * 40, "2031-01-01T09:00:00Z")
    recorder.artifact(syn.receipt(syn.C110, DEPLOYED_AT)).listing(NEWEST, syn.V100, complete=False)
    await _load(recorder.index())
    assert [row["release_match"] for row in (await _ask(graph))["deployed"]] == ["not_known"]


async def test_an_older_listing_does_not_prove_that_no_release_matches_a_later_deployment(
    graph: Any,  # noqa: F811
    folder: Callable[[str], Path],  # noqa: F811
) -> None:
    """The lane document: no_matching_release needs a complete listing at least as new as the deployment.

    The release of C110 was gone before C110 was deployed again, and nobody has listed the releases since.
    """
    recorder = _deployed_110(folder("run")).listing(NEWEST)
    await _load(recorder.artifact(syn.receipt(syn.C110, "2031-01-10T00:00:00Z")).index())
    assert [row["release_match"] for row in (await _ask(graph))["deployed"]] == ["not_known"]


async def test_a_page_that_moves_the_tag_does_not_prove_that_no_release_matches(
    graph: Any,  # noqa: F811
    folder: Callable[[str], Path],  # noqa: F811
) -> None:
    """The same rule: the pages that were not read may hold another release of the deployed commit."""
    moved = syn.release("v1.1.0", syn.C120, syn.V110["published_at"])
    await _load(_deployed_110(folder("run")).listing(NEWEST, moved, complete=False).index())
    assert [row["release_match"] for row in (await _ask(graph))["deployed"]] == ["not_known"]
