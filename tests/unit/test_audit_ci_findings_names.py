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
from pathlib import Path
from typing import Any

import pytest

from tests.unit.test_lower_ci_findings import ALPHA, NIGHT_2, a_run, alert, closed, failing, read, rows, run_item, scan
from tools import lower_ci_findings as ci

pytestmark = pytest.mark.unit

HIDDEN = "other-org/hidden-client"
KINDS = ("job-failures", "scanner-findings")


@pytest.mark.parametrize("field", ["aggregate", "job"])
def test_a_hidden_repository_that_only_a_scan_names_is_known_to_the_run(field: str) -> None:
    """Both fields name a repository and nothing else, so its bare name in a job name is no unknown word."""
    held = scan(ALPHA, "python")
    held[field] |= {"repository": HIDDEN} if field == "aggregate" else {"name": f"Nightly {HIDDEN}"}
    document = read(ALPHA, items=[run_item(ALPHA, 1, "scan hidden-client")], scans=[held])
    said = ci.lower([document], allowed=["scan hidden-client"])
    assert "hidden" not in json.dumps(said)


@pytest.mark.parametrize("marker", [True, False], ids=["with marker", "without marker"])
def test_an_issue_of_anyone_takes_no_fact_away(marker: bool) -> None:
    """Anyone can write an issue in a public repository. Only an accepted creator's item may change what is written."""
    plain = failing(ALPHA, 1)
    issue = run_item(ALPHA, 2, source="someone/build", user={"login": "someone"})
    issue["body"] = issue["body"] if marker else issue["body"].split("<!--")[0]

    def facts(document: dict[str, Any]) -> list[Any]:
        payloads, _ = ci.lower([document], allowed=["nightly / build"])
        edges = [row["to_id"] for row in rows(payloads, "job-failure-ran-in")]
        return [rows(payloads, "job-failures"), sorted(edges)]

    assert facts(plain)[0][0]["check"] == "nightly / build"
    assert facts(plain | {"items": [*plain["items"], issue]}) == facts(plain)


def test_the_last_look_searches_the_manifest_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ci._Lowering, "findings", lambda self: [{"finding_id": f"ci-finding:{HIDDEN}:x"}])
    with pytest.raises(ci.LoweringError, match="a text to be written"):
        ci.lower([failing(ALPHA, 1)])


def test_a_closed_item_asks_about_its_workflows_and_writes_none() -> None:
    called = "synthetic-org/shared-ci/.github/workflows/build.yml@v1"
    document = read(ALPHA, items=[closed(run_item(ALPHA, 1))], runs=[a_run(ALPHA, 1, called)])
    assert not rows(ci.lower([document])[0], "job-failure-ran-in")


SECRET = "zanzibar"  # a private word that is no repository, so no rule about names finds it


def secrets() -> list[dict[str, Any]]:
    """The word in a job name and an own rule id of every state, in two nights that hold the same findings."""
    job = run_item(ALPHA, 1, f"deploy {SECRET} / build")
    jobs = [job, closed(run_item(ALPHA, 2, SECRET)), closed(run_item(ALPHA, 3, f"{SECRET}-x"), reason="not_planned")]
    of = [("python", "open"), ("consumer-own", "dismissed"), ("consumer-own", "fixed")]
    alerts = [
        alert(ALPHA, n, state, category, rule={"id": f"own.{SECRET}.{n}"}, fixed_at="2026-12-28T09:06:00Z")
        for n, (category, state) in enumerate(of, 1)
    ]
    runs = [a_run(ALPHA, 1, "synthetic-org/shared-ci/.github/workflows/build.yml@v1")]
    first = read(ALPHA, items=jobs, runs=runs, alerts=alerts, scans=[scan(ALPHA, "consumer-own")])
    return [first, first | {"read_at": NIGHT_2}]


def test_nothing_allowed_means_no_job_name_and_no_own_rule_id_anywhere(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "reads.jsonl").write_text("\n".join(map(json.dumps, secrets())), encoding="utf-8")
    assert ci.main(["--root", str(tmp_path), "--reads", "reads.jsonl", "--out", "out"]) == 0
    said = "".join(capsys.readouterr()) + "".join(path.read_text("utf-8") for path in (tmp_path / "out").iterdir())
    assert SECRET not in said
    payloads, manifest = ci.lower(secrets())
    assert SECRET not in json.dumps([payloads, manifest])
    assert manifest["left_out"] == {"job name not on the caller's list": 3, "rule id not on the caller's list": 3}
    assert len(manifest["findings"]) == 6
    assert len(rows(payloads, "job-failure-ran-in")) == 4  # the open job, its own and the called workflow, two nights
    assert {finding["last_stated"] for finding in manifest["findings"]} == {"OPEN_AT", "CLOSED_AT", "SET_ASIDE_AT"}


def test_a_listed_text_is_written_and_lets_no_other_through() -> None:
    allowed = [f"deploy {SECRET} / build", f"own.{SECRET}.1"]
    payloads, manifest = ci.lower(secrets(), allowed=allowed)
    written = [row.get("check") or row.get("rule_id") for kind in KINDS for row in rows(payloads, kind)]
    assert sorted(filter(None, written)) == sorted(allowed)
    assert manifest["left_out"] == {"job name not on the caller's list": 2, "rule id not on the caller's list": 2}


def test_a_refusal_over_a_listed_rule_id_repeats_no_word_of_it() -> None:
    rule = f"other-org/{SECRET}"
    with pytest.raises(ci.LoweringError) as refusal:
        ci.lower([read(ALPHA, alerts=[alert(ALPHA, category="consumer-own", rule={"id": rule})])], allowed=[rule])
    assert SECRET not in str(refusal.value)


@pytest.mark.parametrize("listed", [True, False], ids=["listed", "not listed"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_text_that_cannot_be_written_as_it_is_is_counted(kind: str, listed: bool) -> None:
    """``&`` is in no text this reader writes. The finding stays without the text, and the account must say so."""
    text = "Build & test"
    lists = {"items": [run_item(ALPHA, 1, text)]} if kind == "job-failures" else {"alerts": [alert(ALPHA)]}
    if kind == "scanner-findings":
        lists["alerts"][0]["rule"] = {"id": text}
    payloads, manifest = ci.lower([read(ALPHA, **lists)], allowed=[text] if listed else [])
    (row,) = rows(payloads, kind)
    assert text in (row.get("check"), row.get("rule_id")) or sum(manifest["left_out"].values()) == 1
