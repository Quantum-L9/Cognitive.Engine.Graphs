"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, ci-findings, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-CIF: no output of ``tools/lower_ci_findings.py`` names a repository
that is not proven public. The hidden name is put into every field that the reader reads, one at a time.

Everything here is SYNTHETIC: invented owners, repositories, revisions and people.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from tests.unit.test_lower_ci_findings import (
    ALPHA,
    BETA,
    NIGHT_2,
    SHARED,
    _fixed,
    a_run,
    alert,
    closed,
    failing,
    read,
    receipt,
    rows,
    run_item,
    scan,
    visible,
)
from tools import lower_ci_findings as ci

pytestmark = pytest.mark.unit

HIDDEN = "other-org/hidden-client"
CALLED = f"{SHARED}/.github/workflows/build.yml@v1"
DENIED = visible(HIDDEN, private=True, visibility="private")


def texts(documents: list[dict[str, Any]]) -> set[str]:
    """Every job name and rule id in these reads: a caller's list that leaves nothing out."""
    first = [str(item["body"]).split("\n")[0] for document in documents for item in document.get("items", [])]
    jobs = [line.partition("** / **")[2].removesuffix(ci.ITEM_JOB_END) for line in first]
    rules = [str(one["rule"]["id"]) for document in documents for one in document.get("alerts", [])]
    return {*jobs, *(job.rsplit(" / ", 1)[-1] for job in jobs), *rules}


def lower(documents: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """With everything allowed, so that what keeps a hidden name out is the rule under test and not the list."""
    return ci.lower(documents, allowed=texts(documents))


def every_field() -> dict[str, Any]:
    """One read in which every field that the reader reads holds a value that it accepts."""
    items = [run_item(ALPHA, 1), closed(run_item(ALPHA, 2, "lint")), run_item(ALPHA, 3, f"Compare {SHARED}")]
    alerts = [alert(ALPHA), _fixed() | {"number": 8}, alert(ALPHA, 9, category="biome")]
    alerts[1]["html_url"] = f"https://github.com/{ALPHA}/security/code-scanning/8"
    lists = {"items": items, "alerts": alerts, "scans": [scan(ALPHA, "python")], "receipts": [receipt(ALPHA)]}
    lists |= {"runs": [a_run(ALPHA, 1, CALLED), a_run(ALPHA, 50)], "assurance": [{"schema": "l9.assurance/v1"}]}
    return read(ALPHA, **lists)


def leaves(value: Any, at: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    inner = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else []
    return [leaf for key, entry in inner for leaf in leaves(entry, (*at, key))] if inner else [at]


def with_hidden_name() -> list[tuple[str, dict[str, Any]]]:
    """The hidden name in one field at a time: alone, after the value, or in place of a public name."""
    cases = []
    for path in leaves(every_field()):
        for form in ("{hidden}", "{value} {hidden}", "{value}/{hidden}", "{renamed}"):
            document = every_field()
            place: Any = document
            for step in path[:-1]:
                place = place[step]
            value = str(place[path[-1]])
            renamed = value.replace(ALPHA, HIDDEN).replace(SHARED, HIDDEN)
            place[path[-1]] = form.format(hidden=HIDDEN.upper(), value=value, renamed=renamed)
            cases.append((f"{path} {form}", document))
    for text in (HIDDEN, f"build / {HIDDEN}", f".github/workflows/{HIDDEN}", f"{ALPHA}/{HIDDEN}", f"Nightly {HIDDEN}"):
        for field in ("job", "source", "path"):  # the texts of a body, each with a key that it reproduces
            runs = [a_run(name, 1, CALLED) for name in (ALPHA, HIDDEN)]
            cases.append(
                (f"{field} of a body: {text}", read(ALPHA, items=[run_item(ALPHA, 1, **{field: text})], runs=runs))
            )
    for text in (HIDDEN, f"js/{HIDDEN}", f"lint/{HIDDEN}/x"):
        for category in ("codeql-go", "biome", "python"):
            one = alert(ALPHA, category=category, rule={"id": text})
            cases.append((f"rule id of {category}: {text}", read(ALPHA, alerts=[one])))
    return cases


def test_every_field_that_the_reader_reads_has_a_case() -> None:
    """The fields come from the code: a new one that ``every_field`` does not hold fails here."""
    asked: set[Any] = set(ci.LISTS)
    for node in ast.walk(ast.parse(Path(ci.__file__).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            asked |= {arg.value for arg in node.args[:1] if isinstance(arg, ast.Constant)}
        elif (
            isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.ctx, ast.Load)
        ):
            asked.add(node.slice.value)
    fields = {name for name in asked if isinstance(name, str)} - set(ci.LEVEL_CONFIDENCE)
    assert fields <= {step for path in leaves(every_field()) for step in path}
    assert {name for name in vars(ci) if name.startswith("_BODY_")} == {"_BODY_RUN", "_BODY_WORKFLOW"}
    payloads, manifest = lower([every_field()])
    assert {finding["last_stated"] for finding in manifest["findings"]} == {"OPEN_AT", "CLOSED_AT"}
    assert {row["assertion_status"] for row in rows(payloads, "job-failure-ran-in")} == {"observed", "inferred"}
    assert {"suite-runs", "scanner-finding-open-at", "scanner-finding-closed-at"} <= set(manifest["counts"])


def test_a_hidden_name_in_any_one_field_is_in_no_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    written = 0
    for number, (case, document) in enumerate(with_hidden_name()):
        (tmp_path / "reads.jsonl").write_text(json.dumps(document) + "\n", encoding="utf-8")
        allow = [f"--allow={text}" for text in texts([document])]
        code = ci.main(["--root", str(tmp_path), "--reads", "reads.jsonl", "--out", f"out-{number}", *allow])
        written += code == 0
        said = "".join(capsys.readouterr())
        said += "".join(path.read_text(encoding="utf-8") for path in tmp_path.glob(f"out-{number}/*"))
        assert "hidden" not in said.lower(), case
        assert "a text to be written" not in said, case  # each field has a rule of its own
    assert written > 100


@pytest.mark.parametrize("answer", [[], [DENIED]], ids=["none", "private"])
def test_the_address_of_a_run_in_a_hidden_repository_is_no_source_reference(answer: list[dict[str, Any]]) -> None:
    document = read(ALPHA, items=[run_item(ALPHA, 1, source=HIDDEN)], runs=[a_run(HIDDEN, 1, CALLED)])
    document["visibility"] += answer
    payloads, manifest = lower([document])
    assert "hidden" not in json.dumps([payloads, manifest])
    assert len(rows(payloads, "job-failures")) == 1
    assert manifest["left_out"] == {
        "called workflow of a run in a repository not proven public": 1,
        "workflow of a repository not proven public": 1,
    }


@pytest.mark.parametrize("answer", [[], [DENIED]], ids=["none", "private"])
def test_a_workflow_that_another_read_of_the_run_cannot_prove_public_is_not_written(answer: list[Any]) -> None:
    before = failing(ALPHA, 1, called=f"{HIDDEN}/.github/workflows/x.yml@v1")
    after = before | {"read_at": NIGHT_2, "visibility": [*before["visibility"], *answer]}
    before = before | {"visibility": [*before["visibility"], visible(HIDDEN)]}
    assert "hidden" in json.dumps(lower([before]))
    for reads in ([before, after], [after, before]):
        payloads, manifest = lower(reads)
        assert "hidden" not in json.dumps([payloads, manifest])
        assert manifest["left_out"] == {"workflow of a repository not proven public": 2}


def test_a_repository_is_proven_by_its_own_read_unless_another_answer_denies_it() -> None:
    own, other = read(ALPHA, items=[run_item(ALPHA, 1)]), read(BETA, items=[run_item(BETA, 2, source=ALPHA)])
    lower([own, other])
    other["visibility"].append(visible(ALPHA, private=True))
    with pytest.raises(ci.LoweringError, match="not proven public by every read"):
        lower([own, other])


def test_a_bare_name_is_withheld_in_the_texts_of_alerts_and_receipts_and_known_from_a_receipt() -> None:
    alerts = [alert(ALPHA, category="consumer-hidden-client", rule={"id": "own.Hidden-Client_2"})]
    path = ".github/workflows/x-hidden-client.yaml"
    receipts = [receipt(ALPHA, workflow_path=path), receipt(HIDDEN, 9)]
    payloads, manifest = lower([read(ALPHA, alerts=alerts, receipts=receipts, runs=[a_run(ALPHA, 50)])])
    assert "hidden" not in json.dumps([payloads, manifest]).lower()
    assert [len(rows(payloads, kind)) for kind in ("scanner-findings", "suite-runs")] == [1, 1]
    withheld = {"rule id withheld": 1, "scanner instance withheld": 1, "workflow of a suite run withheld": 1}
    assert manifest["left_out"] == withheld | {"receipt of another repository": 1}


def test_a_hidden_repository_called_like_a_word_of_central_rules_costs_none_of_them() -> None:
    document = every_field() | {"alerts": [alert(ALPHA, category="biome", rule={"id": "lint/security/noX"})]}
    document["runs"].append(a_run("other-org/security", 9))
    assert [row["rule_id"] for row in rows(lower([document])[0], "scanner-findings")] == ["lint/security/noX"]


SPELLINGS = ["Hidden-Client", "other-org / hidden-client", "other-org:hidden-client", "x.hidden-client_2"]


@pytest.mark.parametrize("text", SPELLINGS)
@pytest.mark.parametrize("known_from", ["run", "called workflow", "item", "answer"])
def test_a_bare_name_of_a_hidden_repository_is_withheld_in_every_free_text(text: str, known_from: str) -> None:
    """The run knows the name only from one field, which is about another job."""
    items = [run_item(ALPHA, 1, f"scan {text}"), run_item(ALPHA, 2, "lint", path=".github/workflows/hidden-client.yml")]
    runs = {"run": [a_run(HIDDEN, 9)], "called workflow": [a_run(ALPHA, 9, f"{HIDDEN}/.github/workflows/x.yml@v1")]}
    if known_from == "item":  # its key is not its own, so nobody asks about the repository in it
        items.append(run_item(ALPHA, 3, source=HIDDEN, key="0" * 64))
    document = read(ALPHA, items=items, runs=runs.get(known_from, []))
    document["visibility"] += [DENIED] if known_from == "answer" else []
    payloads, manifest = lower([document, document | {"read_at": NIGHT_2}])
    assert "hidden" not in json.dumps([payloads, manifest]).lower()
    assert len(rows(payloads, "job-failures")) == len(items)
    assert manifest["left_out"]["job name withheld"] == 1  # on two nights, and counted once
    assert manifest["left_out"]["workflow whose file has the name of a repository not proven public"] == 2


@pytest.mark.parametrize("name", ["tests", "github", ".github", "workflows", "runs", "repo", "yml", "issues"])
def test_a_hidden_repository_with_an_ordinary_name_refuses_no_read(name: str) -> None:
    plain = every_field()
    jobs = [f"unit{name}", f"{name}suite", "scan alpha", "scan shared-ci"]  # parts of words, and public names
    plain["items"] += [run_item(ALPHA, number, job) for number, job in enumerate(jobs, 4)]
    (payloads, manifest), (expected, account) = (
        lower([plain | {"runs": [*plain["runs"], *more]}]) for more in ([a_run(f"other-org/{name}", 9)], [])
    )
    assert (manifest["counts"], manifest["left_out"]) == (account["counts"], account["left_out"])
    assert "job name withheld" not in manifest["left_out"]
    assert rows(payloads, "job-failures") == rows(expected, "job-failures")


@pytest.mark.parametrize(("login", "end"), [("someone", ""), (ci.ITEM_CREATOR, ""), (ci.ITEM_CREATOR, "<!--")])
def test_only_an_accepted_creators_item_teaches_the_run_a_name(login: str, end: str) -> None:
    issue = run_item(ALPHA, 2, source="someone/build", key="0" * 64, user={"login": login})
    issue["body"] = issue["body"].split(end)[0] if end else issue["body"]  # without its marker it is no item
    payloads, _ = lower([read(ALPHA, items=[run_item(ALPHA, 1), issue])])
    assert ("nightly / build" in json.dumps(payloads)) == (login == "someone" or bool(end))


@pytest.mark.parametrize(
    "value",
    [
        {"left_out": {f"about {HIDDEN}": 1}},
        [{"inputs": [{"repository": HIDDEN}]}],
        f"workflow:{HIDDEN}/.github/workflows/x.yml",
        f"github:{HIDDEN}/actions/runs/7",
        f"github:{ALPHA}/issues/7/{HIDDEN}",
        {"check": "hidden-client"},
        {"instance": "consumer-hidden-client"},
    ],
)
def test_the_last_look_searches_keys_addresses_and_what_follows_them(value: Any) -> None:
    public, bare = frozenset({ALPHA}), ci.bare_names([f"{HIDDEN}.git"])
    with pytest.raises(ci.LoweringError, match="a text to be written"):
        ci.require_public_names(value, public, bare)


def test_a_leading_hyphen_is_no_part_of_an_owner() -> None:
    assert ci.word_pairs(f"--{ALPHA}") == [ALPHA]


def test_the_last_look_searches_the_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ci, "NO_RETIREMENT", f"about {HIDDEN}")
    document = every_field()
    with pytest.raises(ci.LoweringError, match="a text to be written"):
        lower([document])


def test_the_last_look_refuses_a_name_that_one_read_could_not_prove(monkeypatch: pytest.MonkeyPatch) -> None:
    def name_of(self: Any, name: str) -> str:  # as it is, but without what the other reads could not prove
        self.unproven |= {name.lower()} - self.public.keys()
        return str(self.public.get(name.lower(), {}).get("full_name", ""))

    monkeypatch.setattr(ci._Read, "name_of", name_of)
    after = failing(ALPHA, 1, called=f"{HIDDEN}/.github/workflows/x.yml@v1")
    before = after | {"read_at": NIGHT_2, "visibility": [*after["visibility"], visible(HIDDEN)]}
    with pytest.raises(ci.LoweringError, match="a text to be written"):
        lower([before, after])


def test_a_job_name_and_an_own_rule_id_are_written_only_from_the_callers_list() -> None:
    nights = [every_field(), every_field() | {"read_at": NIGHT_2}]
    (payloads, manifest), (every, account) = ci.lower(nights), lower(nights)
    assert not [row for row in rows(payloads, "job-failures") if "check" in row]
    assert {row["rule_id"] for row in rows(payloads, "scanner-findings") if "rule_id" in row} == {"synthetic.rule.one"}
    left_out = {"job name not on the caller's list": 3, "rule id not on the caller's list": 2}  # over two nights
    assert manifest["left_out"] == account["left_out"] | left_out
    # The findings, their states and their workflows are the same with and without the list.
    assert (manifest["findings"], manifest["counts"]) == (account["findings"], account["counts"])
    for rows_of in ("job-failures", "scanner-findings", *ci.EDGE_TYPES):
        named, unnamed = rows(every, rows_of), rows(payloads, rows_of)
        assert [row | {"check": "", "rule_id": ""} for row in named] == [
            row | {"check": "", "rule_id": ""} for row in unnamed
        ]


@pytest.mark.parametrize("text", ["Nightly / build", "nightly / build ", "nightly", "build", "*", ".*", ""])
def test_the_list_is_matched_exactly(text: str) -> None:
    document = failing(ALPHA, 1)
    assert "check" not in rows(ci.lower([document], allowed=[text])[0], "job-failures")[0]
    assert rows(ci.lower([document], allowed=[text, "nightly / build"])[0], "job-failures")[0]["check"]


def test_the_command_takes_the_list_and_has_none_of_its_own(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "reads.jsonl").write_text(json.dumps(failing(ALPHA, 1)) + "\n", encoding="utf-8")
    for out, allow in (("none", []), ("one", ["--allow", "nightly / build"])):
        assert ci.main(["--root", str(tmp_path), "--reads", "reads.jsonl", "--out", out, *allow]) == 0
        said = "".join(capsys.readouterr()) + (tmp_path / out / "batches.jsonl").read_text(encoding="utf-8")
        assert ("nightly / build" in said) == bool(allow)


@pytest.mark.parametrize("rule", ["name_of", "names_unproven"])
def test_the_last_look_refuses_what_a_field_rule_lets_through(rule: str, monkeypatch: pytest.MonkeyPatch) -> None:
    wrong: Any = (lambda self, name: name) if rule == "name_of" else (lambda self, *text: False)
    monkeypatch.setattr(ci._Read, rule, wrong)
    document = failing(ALPHA, 1, called=f"{HIDDEN if rule == 'name_of' else SHARED}/.github/workflows/x.yml@v1")
    document["items"].append(run_item(ALPHA, 2, f"Compare {SHARED if rule == 'name_of' else HIDDEN}"))
    with pytest.raises(ci.LoweringError, match="a text to be written") as refusal:
        lower([document])
    assert "hidden" not in str(refusal.value)


NOT_WRITTEN = "with a character or length that is not written"


@pytest.mark.parametrize("text", ["Build & test", "x" * 201, f"Build & {HIDDEN}"], ids=["character", "length", "name"])
def test_a_text_that_is_not_written_is_counted_once_per_finding_and_repeated_nowhere(text: str) -> None:
    alerts = [alert(ALPHA, 1, rule={"id": text}), alert(ALPHA, 2, category="consumer-own", rule={"id": text})]
    first = read(ALPHA, items=[run_item(ALPHA, 1, text)], alerts=alerts)
    nights = [first, first | {"read_at": NIGHT_2}]
    for allowed in ([], [text]):
        payloads, manifest = ci.lower(nights, allowed=allowed)
        assert manifest["left_out"] == {f"job name {NOT_WRITTEN}": 1, f"rule id {NOT_WRITTEN}": 2}
        assert len(manifest["findings"]) == 3
        assert text not in json.dumps([payloads, manifest])


def test_a_finding_that_states_no_rule_has_no_text_left_out() -> None:
    _, manifest = ci.lower([read(ALPHA, alerts=[alert(ALPHA, 1, rule={"id": None}), alert(ALPHA, 2, rule={})])])
    assert manifest["left_out"] == {}


@pytest.mark.parametrize("given", [{"allowed": "nightly / build"}, {"allowed": ""}, {"creators": {ALPHA: "someone"}}])
def test_one_text_in_place_of_a_list_is_refused_without_repeating_it(given: dict[str, Any]) -> None:
    with pytest.raises(ci.LoweringError, match="^one text stands where a list of texts belongs$"):
        ci.lower([failing(ALPHA, 1)], **given)
