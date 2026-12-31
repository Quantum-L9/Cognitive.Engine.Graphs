"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, test]
tags: [campaign, l9-domain-intelligence-expansion-01, proof, trial]
owner: engine-team
status: active
--- /L9_META ---

What the first repair added beside the auditor's cases, on the same invented data."""

from test_proof import GOOD_ALPHA, ITEMS, corpus, rule, scored, verdict  # noqa: F401


def test_a_saving_smaller_than_the_build_share_is_no_saving():
    assert verdict(join={"tokens": 9980})["comparisons"]["C over A"]["cheaper_on"] == 0  # 30 of build each


def test_an_absurd_path_or_nesting_does_not_stop_the_scoring(corpus):  # noqa: F811
    assert scored(corpus, GOOD_ALPHA | {"path": "x" * 5000}) == (0, 1, 0.0)
    assert rule.score("[" * 100_000 + "]" * 100_000, ITEMS, corpus)["readable"] is False
