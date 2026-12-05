"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, campaign, verify, s4r]
owner: engine-team
status: active
--- /L9_META ---

S4-R blinding: no CEG-only response field can reveal an arm (CTO note on #689), and the S4 blinding
is unchanged.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

VERIFY = Path(__file__).resolve().parents[2] / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY"


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.unit
@pytest.mark.parametrize(
    "leak",
    [
        "the failed gate lists blocking_nodes DQ-3",
        "blocking_nodes_truncated is false",
        "the response carries `evaluation` with a served revision",
        "evaluation.spec_digest is present",
        "evaluation_id is deterministic",
        "every row has evidence_refs",
        "known_weight_fraction is 0.5",
        "the row is abstained",
    ],
)
def test_ceg_only_field_names_are_masked(leak: str) -> None:
    blind = _load(VERIFY / "S4R/blind.py", "s4r_blind_mask")
    masked = blind.mask(f"Q10\n- {leak}\nSOURCES\n- bin/arm-ceg-match")
    for field in ("blocking_nodes", "evaluation_id", "evaluation.", "`evaluation`", "evidence_refs"):
        assert field not in masked
    for field in ("known_weight_fraction", "abstained"):
        assert field not in masked
    assert "SOURCES" not in masked


@pytest.mark.unit
@pytest.mark.parametrize(
    "leak",
    [
        "the tenant is l9-org-r",
        "the row cites curated:ADVANCES:C0->OBJ-1",
        "evaluation e_c05b20f904c88be7353aa4a1d277aacbac06e119614744030f8c2de81281a1ff",
        "spec sha256:ac03b89b06d658f051c4caa22bf8fab45e7143f550d0e956b81f22f28323664b",
    ],
)
def test_ceg_only_values_are_masked(leak: str) -> None:
    blind = _load(VERIFY / "S4R/blind.py", "s4r_blind_values")
    masked = blind.mask(f"Q2\n- {leak}")
    for token in ("l9-org-r", "curated:", "e_c05b20f9", "ac03b89b"):
        assert token not in masked


@pytest.mark.unit
def test_plain_word_evaluation_and_s4_tags_behave_as_specified() -> None:
    blind = _load(VERIFY / "S4R/blind.py", "s4r_blind_mask_plain")
    masked = blind.mask("Q3\n- the outcome links to the evaluation [ceg-match:executable_now]")
    assert "the evaluation" in masked
    assert "ceg-match" not in masked


@pytest.mark.unit
def test_relabel_masks_fields_and_s4_blinding_is_unchanged(tmp_path: Path) -> None:
    blind = _load(VERIFY / "S4R/blind.py", "s4r_blind_relabel")
    head = json.dumps({"_l9_meta": {"status": "active"}})
    run = json.dumps({"run": "iii-1", "answer": "Q1\n- evidence_refs point at records"})
    (tmp_path / "runs.jsonl").write_text(f"{head}\n{run}\n", encoding="utf-8")
    original = blind.s4.HERE
    blind.s4.HERE = tmp_path
    try:
        blind.s4.relabel()
    finally:
        blind.s4.HERE = original
    assert "evidence_refs" not in (tmp_path / "blind.jsonl").read_text(encoding="utf-8")
    s4 = _load(VERIFY / "S4/blind.py", "s4_blind_untouched")
    assert s4.SEED == "ceg-dn-dogfood-s4-v1-blind"
    assert not hasattr(s4, "mask")


@pytest.mark.unit
def test_scorer_reader_needs_only_the_blinded_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The scorer's reader works with runs.jsonl and sealed_map.jsonl gone (audit note, #689)."""
    blind = _load(VERIFY / "S4R/blind.py", "s4r_blind_show")
    head = json.dumps({"_l9_meta": {"status": "active"}})
    runs = [json.dumps({"run": r, "answer": f"Q1\n- answer {n}"}) for n, r in enumerate(("i-1", "iii-1"))]
    (tmp_path / "runs.jsonl").write_text("\n".join([head, *runs]) + "\n", encoding="utf-8")
    original = blind.s4.HERE
    blind.s4.HERE = tmp_path
    try:
        blind.s4.relabel()
        (tmp_path / "runs.jsonl").unlink()
        (tmp_path / "sealed_map.jsonl").unlink()
        blind.show()
        ids = capsys.readouterr().out.split()
        assert ids == ["B01", "B02"]
        blind.show("B01")
        out = capsys.readouterr().out
    finally:
        blind.s4.HERE = original
    assert out.startswith("Q1\n- answer ")
    assert "i-1" not in out
    assert "iii-1" not in out


@pytest.mark.unit
@pytest.mark.parametrize("cap", ["ceg:relationship-evidence-withdrawal", "ceg:contextual-views"])
def test_capability_ids_quoted_out_of_curated_refs_are_masked(cap: str) -> None:
    blind = _load(VERIFY / "S4R/blind.py", f"s4r_blind_cap_{cap}")
    masked = blind.mask(f"Q4\n- C1 resolves M2-L9, which blocks capability `{cap}` (reach 1/3)")
    assert cap not in masked
    assert "M2-L9" in masked


@pytest.mark.unit
def test_edge_types_spec_paths_and_case_variants_are_masked_but_english_verbs_kept() -> None:
    blind = _load(VERIFY / "S4R/blind.py", "s4r_blind_edge_types")
    masked = blind.mask(
        "Q12\n- Downstream_reach: C1 RESOLVES M2-L9; C2 ADVANCES it; see scoring.readiness. GAP-4 resolves A20."
    )
    for token in ("Downstream_reach", "RESOLVES", "ADVANCES", "scoring.readiness"):
        assert token not in masked
    assert "resolves A20" in masked
    assert "M2-L9" in masked
