"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, test]
tags: [campaign, l9-domain-intelligence-expansion-01, proof, answer-key, trial]
owner: engine-team
status: active
--- /L9_META ---

The contamination check of key_check.py tried on an invented key. Nothing here comes from the real one.
"""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
_spec = importlib.util.spec_from_file_location("dix_prf_key_check", Path(__file__).resolve().parents[1] / "key_check.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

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
