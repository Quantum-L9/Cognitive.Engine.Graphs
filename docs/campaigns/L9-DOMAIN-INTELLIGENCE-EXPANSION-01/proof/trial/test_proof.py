"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, test]
tags: [campaign, l9-domain-intelligence-expansion-01, proof, scoring, trial]
owner: engine-team
status: active
--- /L9_META ---

The scoring rule, the decision rule and the contamination check tried on invented repositories, questions and answers.

Nothing here comes from the real question set, key or corpus: ``alpha`` and ``beta`` do not exist.
Run from the repository root: ``pytest docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/proof/trial``.
"""

import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit


def load(name):
    spec = importlib.util.spec_from_file_location(f"dix_prf_{name}", Path(__file__).resolve().parents[1] / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rule, check = load("score"), load("key_check")

ITEMS = {("alpha", "build.txt", "pear-7"), ("beta", "deep/plan.txt", "pear-7")}
GOOD_ALPHA = {"repository": "alpha", "path": "build.txt", "line": 5, "value": "pear-7"}
GOOD_BETA = {"repository": "beta", "path": "deep/plan.txt", "line": 1, "value": "pear-7"}


@pytest.fixture
def corpus(tmp_path):
    (tmp_path / "corpus/alpha").mkdir(parents=True)
    (tmp_path / "corpus/beta/deep").mkdir(parents=True)
    (tmp_path / "corpus/alpha/build.txt").write_text("a\nb\nc\nd\nuse pear-7\nf\ng\nh\nuse plum-2\n")
    (tmp_path / "corpus/beta/deep/plan.txt").write_text("pear-7\n")
    (tmp_path / "outside.txt").write_text("pear-7\n")
    return tmp_path / "corpus"


def scored(corpus, *rows):
    result = rule.score(json.dumps(list(rows)), ITEMS, corpus)
    return result["matched"], result["unsupported"], round(result["f1"], 3)


def test_complete_empty_short_and_repeated_answers(corpus):
    assert scored(corpus, GOOD_ALPHA, GOOD_BETA) == (2, 0, 1.0)
    assert scored(corpus) == (0, 0, 0.0)
    assert scored(corpus, GOOD_ALPHA) == (1, 0, 0.667)  # a missing item costs recall
    assert scored(corpus, GOOD_ALPHA, GOOD_ALPHA | {"line": 6}, GOOD_BETA) == (2, 0, 1.0)  # counted once


@pytest.mark.parametrize(("line", "outcome"), [(3, (1, 0)), (7, (1, 0)), (2, (0, 1)), (8, (0, 1)), (0, (0, 1)), (99, (0, 1))])
def test_a_citation_may_be_two_lines_off_and_no_more(corpus, line, outcome):
    assert scored(corpus, GOOD_ALPHA | {"line": line})[:2] == outcome


@pytest.mark.parametrize(
    "row",
    [
        {"repository": "alpha", "path": "build.txt", "line": 9, "value": "plum-2"},  # true, but not what was asked
        GOOD_ALPHA | {"value": "pear-8"},  # not in the file
        GOOD_ALPHA | {"value": ""},
        GOOD_ALPHA | {"path": "gone.txt"},
        GOOD_ALPHA | {"repository": "gamma"},
        GOOD_ALPHA | {"repository": "..", "path": "outside.txt", "line": 1},
        GOOD_ALPHA | {"line": "5"},
        GOOD_ALPHA | {"line": True},
        GOOD_ALPHA | {"score": 0.25},  # a field only one arm would have
        {"repository": "alpha", "path": "build.txt", "value": "pear-7"},
        "alpha:build.txt:5",
    ],
)
def test_every_other_row_is_unsupported(corpus, row):
    assert scored(corpus, row) == (0, 1, 0.0)
    assert scored(corpus, GOOD_ALPHA, GOOD_BETA, row) == (2, 1, 0.8)


@pytest.mark.parametrize("answer", ["", "I do not know", "[", "[{]", '{"repository": "alpha"}'])
def test_an_unreadable_answer_scores_zero_and_says_so(corpus, answer):
    assert rule.score(answer, ITEMS, corpus) == {"f1": 0.0, "matched": 0, "readable": False, "unsupported": 0}


def test_text_around_the_array_is_ignored(corpus):
    assert rule.score(f"Here:\n```json\n{json.dumps([GOOD_ALPHA])}\n```", ITEMS, corpus)["matched"] == 1


def test_blinding_drops_what_only_one_arm_could_produce(corpus):
    rows = [GOOD_BETA, GOOD_ALPHA | {"score": 0.25}, GOOD_ALPHA | {"value": "graph:edge:9"}, GOOD_ALPHA]
    assert rule.blind(json.dumps(rows), corpus) == [GOOD_ALPHA, GOOD_BETA]


QUESTIONS = [{"q": f"X{n}", "stratum": "join"} for n in range(1, 9)] + [{"q": f"Y{n}", "stratum": "single"} for n in range(1, 5)]
METERED = [{"step": "describe", "arms": ["B", "C"], "tokens": 3000}, {"step": "load", "arms": ["C"], "tokens": 6000}]


def world(join=(), single=()):
    """Every arm the same, then arm C changed on the questions of one stratum."""
    table = {(arm, row["q"]): {"calls": 10, "f1": 0.8, "tokens": 10_000, "unsupported": 0} for arm in rule.ARMS for row in QUESTIONS}
    for row in QUESTIONS:
        table["C", row["q"]] |= dict(join if row["stratum"] == "join" else single)
    return table


def verdict(build=METERED, **change):
    return rule.decide(QUESTIONS, world(**change), build)


def test_no_difference_is_no_leverage():
    assert verdict()["verdict"] == "no demonstrated leverage"


def test_equal_answers_at_a_much_lower_cost_are_leverage():
    result = verdict(join={"tokens": 6000})
    assert (result["verdict"], result["why"]) == ("leverage", "the claim rule holds")
    assert result["comparisons"]["C over A"]["token_ratio"] == 0.603  # 6000 and 30 of build, over 10000


def test_better_answers_at_no_greater_cost_are_leverage():
    assert verdict(join={"f1": 0.9})["verdict"] == "leverage"


@pytest.mark.parametrize(
    "change",
    [
        {"tokens": 7000},  # the build brings it over 0.70
        {"tokens": 6000, "f1": 0.74},
        {"tokens": 6000, "unsupported": 1},
        {"tokens": 6000, "calls": 11},
        {"f1": 0.89},
        {"f1": 0.9, "tokens": 10_600},
    ],
)
def test_one_condition_missed_is_no_leverage(change):
    assert verdict(join=change)["verdict"] == "no demonstrated leverage"


@pytest.mark.parametrize(("cheaper", "expected"), [(6, "leverage"), (5, "no demonstrated leverage")])
def test_the_saving_must_show_on_six_of_eight_questions(cheaper, expected):
    table = world(join={"tokens": 1000})
    for number in range(cheaper + 1, 9):
        table["C", f"X{number}"]["tokens"] = 10_000
    assert rule.decide(QUESTIONS, table, METERED)["verdict"] == expected


def test_one_lucky_question_is_not_better_answers():
    table = world()
    for arm in ("A", "B"):
        table[arm, "X1"]["f1"] = 0.0
    table["C", "X1"]["f1"] = 1.0
    row = rule.decide(QUESTIONS, table, METERED)["comparisons"]["C over A"]
    assert (row["correctness_gain"], row["better_on"], row["beats"]) == (0.125, 1, False)


def test_both_comparisons_must_hold():
    table = world(join={"tokens": 6000})
    for row in QUESTIONS[:8]:
        table["B", row["q"]]["tokens"] = 6000
    result = rule.decide(QUESTIONS, table, METERED)
    assert [row["beats"] for row in result["comparisons"].values()] == [True, False]
    assert result["verdict"] == "no demonstrated leverage"


@pytest.mark.parametrize("build", [[], [*METERED, {"step": "map", "arms": ["C"], "tokens": None}]])
def test_a_build_that_was_not_metered_cannot_win(build):
    assert verdict(build, join={"tokens": 1000})["why"] == "the build was not metered in full"


def test_an_expensive_build_eats_the_saving():
    build = [*METERED, {"step": "map", "arms": ["C"], "tokens": 1_000_000}]
    assert verdict(build, join={"tokens": 6000})["verdict"] == "no demonstrated leverage"


def test_harm_or_the_same_saving_on_the_controls_takes_the_claim_away():
    assert verdict(join={"tokens": 6000}, single={"f1": 0.7})["why"] == "worse on the control questions"
    assert "not the cause" in verdict(join={"tokens": 6000}, single={"tokens": 6000})["why"]


def runs(**change):
    base = {"answer": json.dumps([GOOD_ALPHA]), "first_input": 5000, "last_input": 9000, "last_output": 200, "tool_calls": 4}
    return [{"arm": arm, "q": row["q"], "n": n} | base | change for arm in rule.ARMS for row in QUESTIONS for n in rule.RUNS]


def test_the_tokens_of_a_run_are_what_it_added_and_the_longer_prompt_counts(corpus):
    rows = runs()
    for row in rows:
        if row["arm"] == "C":
            row |= {"first_input": 5300, "last_input": 9300}
    key = [{"q": row["q"], "repository": "alpha", "path": "build.txt", "value": "pear-7"} for row in QUESTIONS]
    table = rule.summarize(QUESTIONS, key, corpus, rows)
    assert (table["A", "X1"]["tokens"], table["C", "X1"]["tokens"]) == (4200, 4500)
    assert table["C", "X1"]["f1"] == 1.0


@pytest.mark.parametrize("rows", [runs()[1:], [*runs(), runs()[0]]])
def test_a_missing_or_repeated_run_is_not_measured(corpus, rows):
    with pytest.raises(ValueError, match="not measured"):
        rule.summarize(QUESTIONS, [], corpus, rows)


INVENTED = {
    "KEY.jsonl": [{"path": "deep/plan.txt", "value": "pear-7"}],
    "QUESTIONS.jsonl": [{"text": "Which file uses the pear?"}],
}


@pytest.fixture
def hits(monkeypatch, tmp_path):
    monkeypatch.setattr(check, "records", INVENTED.__getitem__)

    def run(text):
        (tmp_path / "change").write_text(text)
        return check.check_diff(tmp_path / "change")

    return run


def test_a_change_that_shares_nothing_is_clean(hits):
    assert hits("+++ b/deep/plan.txt\n+nothing\n pear-7\n-pear-7\n") == []


@pytest.mark.parametrize("word", ["deep/plan.txt", "pear-7", "Which file uses the pear?", "KEY.jsonl"])
def test_an_added_line_with_a_word_of_the_key_or_a_question_is_named(hits, word):
    assert hits(f"+++ b/x\n+see {word} there\n") == [f"the change adds {word!r}"]


def test_audit_every_way_to_win_is_in_the_hypothesis():
    text = Path(check.__file__).with_name("PREREG.md").read_text("utf-8").split("**H-X.**")[1].split("**Where")[0]
    assert verdict(join={"f1": 0.9, "tokens": 10_400})["verdict"] != "leverage" or ("0.10" in text and "1.05" in text)
    assert verdict(join={"f1": 0.75, "tokens": 6000})["verdict"] != "leverage" or "0.05" in text


@pytest.mark.parametrize("cost", [600_000, None])
def test_audit_a_step_is_charged_to_arm_a_when_arm_a_uses_it(cost):
    assert verdict([*METERED, {"step": "x", "arms": ["A"], "tokens": cost}])["build_tokens"]["A"] == cost


@pytest.mark.parametrize("path", ["a\0b", "\ud800"])
def test_audit_a_path_that_cannot_exist_is_unsupported(corpus, path):
    assert scored(corpus, GOOD_ALPHA | {"path": path}) == (0, 1, 0.0)


def test_audit_the_middle_run_of_three_counts(corpus):
    answers = {1: [{}, {}], 2: [GOOD_ALPHA, {}], 3: [GOOD_ALPHA]}
    rows = [row | {"answer": json.dumps(answers[row["n"]]), "tool_calls": row["n"], "last_input": 9000 * row["n"]} for row in runs()]
    table = rule.summarize(QUESTIONS, [GOOD_ALPHA | {"q": row["q"]} for row in QUESTIONS], corpus, rows)
    assert table["A", "X1"] == {"calls": 2, "f1": pytest.approx(2 / 3), "tokens": 13_200, "unsupported": 1}


@pytest.mark.parametrize(("better", "beats"), [(2, False), (3, True)])
def test_audit_better_answers_must_show_on_three_questions(better, beats):
    table = world()
    for arm, number in ((arm, number) for arm in ("A", "B") for number in range(1, better + 1)):
        table[arm, f"X{number}"]["f1"] = 0.4
    assert rule.decide(QUESTIONS, table, METERED)["comparisons"]["C over A"]["beats"] is beats
