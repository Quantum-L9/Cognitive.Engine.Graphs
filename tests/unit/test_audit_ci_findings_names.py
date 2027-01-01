"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, audit, ci-findings, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-CIF-3: the auditor's tests of which names a run of
``tools/lower_ci_findings.py`` knows and whose text may take facts away. Everything here is SYNTHETIC.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.unit.test_lower_ci_findings import ALPHA, a_run, closed, failing, read, rows, run_item, scan
from tools import lower_ci_findings as ci

pytestmark = pytest.mark.unit

HIDDEN = "other-org/hidden-client"


@pytest.mark.parametrize("field", ["aggregate", "job"])
def test_a_hidden_repository_that_only_a_scan_names_is_known_to_the_run(field: str) -> None:
    """Both fields name a repository and nothing else, so its bare name in a job name is no unknown word."""
    held = scan(ALPHA, "python")
    held[field] |= {"repository": HIDDEN} if field == "aggregate" else {"name": f"Nightly {HIDDEN}"}
    said = ci.lower([read(ALPHA, items=[run_item(ALPHA, 1, "scan hidden-client")], scans=[held])])
    assert "hidden" not in json.dumps(said)


@pytest.mark.parametrize("marker", [True, False], ids=["with marker", "without marker"])
def test_an_issue_of_anyone_takes_no_fact_away(marker: bool) -> None:
    """Anyone can write an issue in a public repository. Only an accepted creator's item may change what is written."""
    plain = failing(ALPHA, 1)
    issue = run_item(ALPHA, 2, source="someone/build", user={"login": "someone"})
    issue["body"] = issue["body"] if marker else issue["body"].split("<!--")[0]

    def facts(document: dict[str, Any]) -> list[Any]:
        payloads, _ = ci.lower([document])
        edges = [row["to_id"] for row in rows(payloads, "job-failure-ran-in")]
        return [rows(payloads, "job-failures"), sorted(edges)]

    assert facts(plain | {"items": [*plain["items"], issue]}) == facts(plain)


def test_the_last_look_searches_the_manifest_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ci._Lowering, "findings", lambda self: [{"finding_id": f"ci-finding:{HIDDEN}:x"}])
    with pytest.raises(ci.LoweringError, match="a text to be written"):
        ci.lower([failing(ALPHA, 1)])


def test_a_closed_item_asks_about_its_workflows_and_writes_none() -> None:
    called = "synthetic-org/shared-ci/.github/workflows/build.yml@v1"
    document = read(ALPHA, items=[closed(run_item(ALPHA, 1))], runs=[a_run(ALPHA, 1, called)])
    assert not rows(ci.lower([document])[0], "job-failure-ran-in")
