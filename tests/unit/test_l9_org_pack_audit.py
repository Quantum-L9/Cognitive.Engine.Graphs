"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, audit, l9-org, ceg-domain-neutral-dogfood]
owner: engine-team
status: active
--- /L9_META ---

CEG-DOMAIN-NEUTRAL-DOGFOOD: independent audit of lane S1 (PR #670).

Spec: docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/SUCCESSOR-CAMPAIGN.md (S1),
FIRST-PROOF.md and the verifier pre-registration in lanes/VERIFY/.
Audit notes: docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S1/AUDIT.md.

The auditor owns this file. The lane builder must not edit, move or delete it.
Each failing test is one finding. Fix the cause the test names; never weaken the test.

* A1. Reach counts closed findings. The pack defines ``(Finding)-[:BLOCKS]->(Capability)``
  as "an open finding blocks a capability" and gives ``Finding`` a ``finding_state``. Reach
  still counts capabilities behind a *closed* finding as unblocked by resolving it. Unit check
  on the scoring expression, plus the same behaviour on a real Neo4j.
* A2. The FIRST-PROOF section 7 claim rule must agree with the verifier's pre-registration.
  ``lanes/VERIFY/QUESTIONS.md`` section 4 (PR #668, bound to 0c0a3d9) fixes "leverage
  demonstrated" as "arm iii beats both i and ii", and says replacement and incremental "do
  not change it". S1 rewrites section 7 so incremental leverage alone (iv beats ii) counts as
  demonstrated leverage. A criterion is not relaxed after pre-registration by the lane under
  evaluation (L9-CORRECTNESS-001, L9-ADMISSION-001). The S1 exit criterion also requires the
  pre-registration to be committed on the tree.
* A3 (confirmation, expected to pass). The materially different reasoning is exercised on a
  real graph, not only as Cypher text: executable_now excludes the decision-blocked
  intervention, strategic_unblock ranks it with readiness unknown, and reach crosses three
  DEPENDS_ON hops.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import validate_native_bytes
from engine.config.schema import DomainSpec
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

DOMAIN_ID = "l9-org"
SPEC_PATH = DESIGN_PACKS_ROOT / DOMAIN_ID / "spec.yaml"
CAMPAIGN = Path(__file__).resolve().parents[2] / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26"
FIRST_PROOF = CAMPAIGN / "FIRST-PROOF.md"
QUESTIONS = CAMPAIGN / "lanes/VERIFY/QUESTIONS.md"
PREREG = CAMPAIGN / "lanes/VERIFY/PREREG.md"


def _spec() -> DomainSpec:
    return validate_native_bytes(SPEC_PATH.read_bytes(), DOMAIN_ID, complete=True)


def _reach_expression() -> str:
    dim = next(d for d in _spec().scoring.dimensions if d.name == "downstream_reach")
    return " ".join((dim.expression or "").split())


# ── A1: reach must not count capabilities behind a closed finding ────────────


@pytest.mark.unit
def test_a1_reach_through_a_finding_only_counts_open_findings() -> None:
    """Resolving a closed finding unblocks nothing, so it must contribute no reach."""
    reach = _reach_expression()
    via_finding = re.search(r"\(candidate\)-\[:RESOLVES\]->(?P<rest>.*?)\|", reach)
    assert via_finding, reach
    segment = via_finding.group("rest")
    message = (
        "A1: downstream_reach counts capabilities behind a closed finding as unblocked; "
        f"the RESOLVES->Finding->BLOCKS path does not require finding_state = 'open': {segment}"
    )
    assert "finding_state" in segment, message
    assert "'open'" in segment, message


# ── A2: claim rule after pre-registration ─────────────────────────────────────


def _section(text: str, number: str) -> str:
    match = re.search(rf"^## {re.escape(number)}.*?(?=^## |\Z)", text, flags=re.M | re.S)
    assert match, number
    return " ".join(match.group(0).split())


@pytest.mark.unit
def test_a2_verifier_pre_registration_is_committed_on_this_tree() -> None:
    """S1 exit: 'FIRST-PROOF section 4 pre-registration is committed and signed by the verifier'."""
    assert PREREG.is_file(), (
        "A2: lanes/VERIFY/PREREG.md and QUESTIONS.md (PR #668, on main) are absent from this tree; "
        "merge origin/main into the lane branch and reconcile FIRST-PROOF section 7 with them"
    )
    assert QUESTIONS.is_file()


@pytest.mark.unit
def test_a2_first_proof_claim_rule_matches_the_pre_registered_verdict_rule() -> None:
    """Demonstrated leverage stays the pre-registered rule: arm iii beats both i and ii."""
    if not QUESTIONS.is_file():
        pytest.fail("A2: the pre-registered verdict rule (lanes/VERIFY/QUESTIONS.md section 4) is not on this tree")
    questions = _section(QUESTIONS.read_text(encoding="utf-8"), "4.")
    assert "**leverage demonstrated** only if X = iii beats both i and ii" in questions
    assert "Replacement and incremental are reported alongside it and do not change it" in questions
    claim = _section(FIRST_PROOF.read_text(encoding="utf-8"), "7.")
    assert "at least one of the two claims holds" not in claim, (
        "A2: FIRST-PROOF section 7 records demonstrated leverage when incremental leverage "
        "(iv beats ii) alone holds; the verifier's pre-registered rule excludes that"
    )


# ── Real-graph behaviour (A1 behaviour, A3 confirmation) ─────────────────────


def _edge(from_id: str, to_id: str, ref: str) -> dict[str, Any]:
    return {
        "from_id": from_id,
        "to_id": to_id,
        "evidence_ref": ref,
        "source_ref": "audit:s1",
        "confidence": 1.0,
        "assertion_status": "reported",
        "polarity": "positive",
    }


def _intervention(iid: str, readiness: float, effort: float, kind: str = "change") -> dict[str, Any]:
    return {
        "intervention_id": iid,
        "objective_id": "obj-1",
        "intervention_kind": kind,
        "readiness": readiness,
        "estimated_effort": effort,
    }


@pytest.fixture
async def l9_org_graph(
    neo4j_container: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[None]:
    from engine.config.loader import DomainPackLoader
    from engine.config.settings import settings
    from engine.graph.driver import GraphDriver
    from engine.handlers import handle_sync, init_dependencies
    from engine.state import get_state

    monkeypatch.setattr(settings, "match_consumer_knownness_missing_evidence_enabled", True)
    monkeypatch.setattr(settings, "match_gate_exclusion_diagnostics_enabled", True)
    driver = GraphDriver(
        uri=neo4j_container["uri"], username=neo4j_container["user"], password=neo4j_container["password"]
    )
    await driver.connect()
    await driver.execute_query(
        cypher=f"CREATE OR REPLACE DATABASE `{DOMAIN_ID}` WAIT", parameters={}, database="system"
    )
    (tmp_path / DOMAIN_ID).mkdir()
    shutil.copy(SPEC_PATH, tmp_path / DOMAIN_ID / "spec.yaml")
    get_state().reset()
    init_dependencies(driver, DomainPackLoader(config_path=str(tmp_path)))

    async def sync(entity_type: str, batch: list[dict[str, Any]]) -> None:
        result = await handle_sync(DOMAIN_ID, {"entity_type": entity_type, "batch": batch})
        assert result.get("status") in ("ok", "success"), result

    await sync("objectives", [{"objective_id": "obj-1"}])
    await sync("capabilities", [{"capability_id": f"cap-{x}"} for x in "abcdex"])
    await sync(
        "findings",
        [{"finding_id": "f-1", "finding_state": "open"}, {"finding_id": "f-2", "finding_state": "closed"}],
    )
    await sync("decisions", [{"decision_id": "dq-3", "decided": False}])
    await sync(
        "interventions",
        [
            _intervention("C0", 1.0, 0.0, "no_intervention"),
            _intervention("C1", 0.6, 40.0),
            _intervention("C2", 0.8, 20.0),
            _intervention("C3", 0.8, 20.0),
        ],
    )
    await sync(
        "depends-on", [_edge("cap-b", "cap-a", "d1"), _edge("cap-c", "cap-b", "d2"), _edge("cap-d", "cap-c", "d3")]
    )
    await sync("blocks", [_edge("f-1", "cap-a", "b1"), _edge("f-2", "cap-x", "b2")])
    await sync("resolves", [_edge("C1", "f-1", "r1"), _edge("C3", "f-2", "r2")])
    await sync("delivers", [_edge("C2", "cap-e", "v1")])
    await sync("requires-decision", [_edge("C1", "dq-3", "q1")])
    yield
    await driver.close()


async def _rows(direction: str) -> dict[str, dict[str, Any]]:
    from engine.handlers import handle_match

    response = await handle_match(
        DOMAIN_ID, {"query": {"objective_id": "obj-1"}, "match_direction": direction, "top_n": 10}
    )
    return {row["candidate"]["intervention_id"]: row for row in response["candidates"]}


@pytest.mark.integration
async def test_a1_real_graph_resolving_a_closed_finding_unblocks_nothing(l9_org_graph: None) -> None:
    rows = await _rows("strategic_unblock")
    reach = rows["C3"]["dimension_scores"]["downstream_reach"]
    assert reach == pytest.approx(0.0), f"A1: C3 resolves only the closed f-2, yet downstream_reach = {reach}"


@pytest.mark.integration
async def test_a3_real_graph_decision_gate_and_multi_hop_reach_are_exercised(l9_org_graph: None) -> None:
    strategic = await _rows("strategic_unblock")
    executable = await _rows("executable_now")
    # Reach: cap-a plus its three DEPENDS_ON dependents = 4, scored 4 / (4 + 2).
    assert strategic["C1"]["dimension_scores"]["downstream_reach"] == pytest.approx(4 / 6)
    assert strategic["C2"]["dimension_scores"]["downstream_reach"] == pytest.approx(1 / 3)
    # strategic_unblock ranks C1 with readiness unknown; executable_now does not admit it.
    assert strategic["C1"].get("score") is not None
    assert strategic["C1"]["dimension_known"]["readiness"] is False
    assert executable.get("C1") is None or executable["C1"].get("score") is None
    assert executable["C2"].get("score") is not None


# ── S2 lowering (PR #671): compiled facts must describe the subject, not its tests ──
#
# B1. S2c F4 (lanes/S2/COMPILE-RECEIPT.md) records that EXPOSES edges read from test files are a
#     test fixture misread as served surface. The lowering turns every Topology EXPOSES,
#     IMPLEMENTS and GOVERNED_BY edge into an l9-org fact, including the 12 whose only evidence is
#     a test file. These include CEG and EIE unit tests and Topology's own
#     tests/fixtures/semantic_assertion_repository, which supplies both Contract nodes and both
#     DECLARES edges. A test fixture's routes and contracts are not facts about the L9 organization.
# B2. Topology GOVERNED_BY (an artifact is governed by a contract) is lowered as DECLARES (a
#     repository declares a contract). Those are different relations: the pack's own
#     GOVERNED_BY runs Capability -> Contract. Relabelling a relation to fit the ontology
#     distorts the domain semantics (operator direction 2026-12-04).

S2_SNAPSHOT = DESIGN_PACKS_ROOT / DOMAIN_ID / "s2-snapshot"
_TEST_SEGMENTS = frozenset({"test", "tests"})


def _s2_batches() -> list[dict[str, Any]]:
    import json

    lines = (S2_SNAPSHOT / "batches.jsonl").read_text(encoding="utf-8").splitlines()[1:]
    return [json.loads(line) for line in lines]


def _compiled_source_path(source_ref: str) -> str | None:
    """``s2c:sha256:<hex>:<path>:<line>`` -> ``<path>``; None for a curated source."""
    match = re.fullmatch(r"s2c:sha256:[0-9a-f]{64}:(?P<path>.+):(?P<line>\d+|None)", source_ref)
    return match.group("path") if match else None


def _is_test_path(path: str) -> bool:
    parts = path.split("/")
    return bool(_TEST_SEGMENTS & set(parts[:-1])) or parts[-1].startswith("test_")


@pytest.mark.unit
def test_b1_no_lowered_compiled_fact_rests_only_on_a_test_file() -> None:
    from_tests = [
        (payload["entity_type"], row["evidence_ref"], path)
        for payload in _s2_batches()
        for row in payload["batch"]
        if "source_ref" in row
        and (path := _compiled_source_path(row["source_ref"])) is not None
        and _is_test_path(path)
    ]
    assert from_tests == [], (
        f"B1: {len(from_tests)} lowered compiled edges rest only on a test file (S2c F4), e.g. {from_tests[:3]}"
    )


@pytest.mark.unit
def test_b2_topology_governed_by_is_not_relabelled_as_declares() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("l9_org_s2_lower_audit", S2_SNAPSHOT / "lower.py")
    assert spec is not None
    assert spec.loader is not None
    lower = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lower)
    mapping = lower.COMPILED_EDGE.get("GOVERNED_BY")
    assert mapping is None or lower.EDGE_TYPES.get(mapping[2]) != "DECLARES", (
        f"B2: Topology GOVERNED_BY (artifact governed by contract) is lowered as DECLARES: {mapping}"
    )


# B3. Campaign records disagree on whether DQ-3 is decided, and W1 depends on it. curated.yaml
#     lowers DQ-3 as `decided: false`, citing CENSUS §A (open), which M2B-CLOSE and VERIFY PREREG
#     F8 agree with. PR #666's M2-L9 SPEC says withdrawal contract v1, the DQ-3 wire form, "is
#     admitted on both sides" (the CEG CTO, plus EIE D19 = A "on 2026-12-04 at about 23:00 EST").
#     No D19 record exists on EIE main at the S2c-pinned 856901f. The auditor does not pick a side.
#     The finding is that the lowering records one reading without naming the conflicting record.
#     The lane receipt must name it, so that S3/W1 and the verifier can see that DQ-3's state is
#     contested.


@pytest.mark.unit
def test_b3_lower_receipt_names_the_conflicting_dq3_record() -> None:
    receipt = (CAMPAIGN / "lanes/S2/LOWER-RECEIPT.md").read_text(encoding="utf-8")
    message = (
        "B3: curated DQ-3 is decided: false (CENSUS §A), while PR #666's M2-L9 SPEC records contract v1 "
        "as admitted by CEG and EIE (D19 = A); LOWER-RECEIPT must name that conflicting record"
    )
    assert "DQ-3" in receipt, message
    assert "D19" in receipt, message


# ── F-S4-6 taxonomy-target report (PR #679) ────────────────────────────────────
#
# C1. Spec (CTO, from S4-RESULT.md:189): "default write semantics unchanged beyond reporting". The
#     taxonomy-target check runs on every node sync whatever the flag says, and a failure of that
#     read-only check raises ExecutionError before the write. So with the flag off, a sync that
#     succeeded before can now fail and write nothing because of the report alone. The report may
#     be unavailable; the write must not depend on it while the flag is off.


@pytest.mark.unit
async def test_c1_flag_off_a_failed_taxonomy_check_does_not_block_the_write() -> None:
    from unittest.mock import AsyncMock, MagicMock

    from engine.config.settings import settings
    from engine.handlers import handle_sync, init_dependencies
    from engine.state import get_state

    assert settings.sync_taxonomy_missing_target_refused_enabled is False
    writes: list[str] = []

    async def execute_query(*, cypher: str, parameters: dict[str, Any], database: str) -> list[Any]:
        if "AS missing" in cypher:
            raise RuntimeError("transient read failure in the report-only check")
        writes.append(cypher)
        return []

    driver = MagicMock()
    driver.execute_query = AsyncMock(side_effect=execute_query)
    loader = MagicMock()
    loader.load_domain.return_value = _spec()
    get_state().reset()
    try:
        init_dependencies(driver, loader)
        row = {"intervention_id": "C9", "objective_id": "OBJ-1", "intervention_kind": "change"}
        result = await handle_sync(DOMAIN_ID, {"entity_type": "interventions", "batch": [row]})
    finally:
        get_state().reset()
    assert any("MERGE (n:Intervention" in cypher for cypher in writes), (
        "C1: with the flag off, a failed report-only taxonomy check prevented the write"
    )
    assert result.get("status") == "success", result


# ── VERIFY S4 (PR #674): conformance to the pre-registration, not a re-score ─────
#
# The auditor does not re-score the arms; scoring is the verifier's. These checks pin two
# disclosed deviations (S4-RESULT §5) where the execution did not conform to the pre-registration.
# V1. QUESTIONS.md §3: "The verifier scores blind to arm identity: answers are relabelled with
#     random ids before scoring." The scores were produced with arm identity visible (deviation 1).
# V2. REPLAY.md §3 step 3: re-run each recorded request "and each witness variant W1-W7", rebuilt
#     by the verifier. Only the base snapshot and one insertion-order permutation were replayed.
# Whether to accept either deviation, or to redo the step, is the CTO's or the operator's call.

VERIFY_S4 = CAMPAIGN / "lanes/VERIFY/S4"


def _jsonl_records(path: Path) -> list[dict[str, Any]]:
    import json

    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[1:]]


@pytest.mark.unit
def test_v1_scores_were_produced_blind_to_arm_identity() -> None:
    runs = [r["run"] for r in _jsonl_records(VERIFY_S4 / "scores.jsonl") if "run" in r]
    labelled = [r for r in runs if re.fullmatch(r"(i|ii|iii|iv)-\d+", r)]
    assert labelled == [], (
        f"V1: QUESTIONS.md §3 requires blind scoring (random ids); scores are keyed by arm: {labelled}"
    )


@pytest.mark.unit
def test_v2_replay_reruns_every_witness_variant() -> None:
    names = " ".join(r.get("name", "") for r in _jsonl_records(VERIFY_S4 / "replay.jsonl")).lower()
    # A permuted insertion-order replay (S4-RESULT §1.2, "seed 7") counts as W6.
    covered = {"w6"} if "seed" in names else set()
    missing = [w for w in ("w1", "w2", "w3", "w4", "w5", "w6", "w7") if w not in names and w not in covered]
    assert missing == [], f"V2: REPLAY.md §3 re-runs each witness variant W1-W7; not replayed: {missing}"


# ── VERIFY S4-R (PR #683): pre-registration keeps the PREREG §4 bands ──────────────────────
#
# The auditor checked S4R-PREREG.md against FIRST-PROOF §7, PREREG §4, QUESTIONS §4 and S4-RESULT.
# Every S4 fact it cites matches: the medians, the 1-of-3 Q13 match, the 0.500 order agreement,
# the DQ-3 / DN-D1 exclusions, the 45-call budget, the blind seed pattern and key commit 9e3473f.
# The isolation statement holds: no R1-R4 change was on main or open when it was committed. The
# claim rule, the equal and beats bands, the inconclusive rule and k* > 20 are unchanged. Exactly 3
# runs tightens "at least 3", and that is stated.
#
# S4R-1. §4 says the bands come from PREREG §4 "verbatim in effect". Its cost-reduction branch reads
#   "tool calls and wall time not greater" and drops PREREG's "both with the 5 % tolerance". That is
#   a change to a pre-registered band, and it gives no justification. It tightens the band rather
#   than loosens it, but a comparison PREREG would call "not greater" can now fail. Restore the
#   tolerance, or state and justify the change.

_S4R_PREREG = (
    Path(__file__).resolve().parents[2]
    / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4R-PREREG.md"
)


@pytest.mark.unit
def test_s4r_1_cost_reduction_branch_keeps_the_prereg_tolerance() -> None:
    text = _S4R_PREREG.read_text(encoding="utf-8")
    branch = re.search(r"^- \*\*Cost-reduction branch:\*\*.*$", text, flags=re.M)
    assert branch, "S4R-1: the cost-reduction branch is not stated"
    assert re.search(r"5\s*%|toleran", branch.group(0)), (
        "S4R-1: the cost-reduction branch drops PREREG §4's 5 % tolerance on tool calls and wall "
        f"time, while §4 claims the bands are unchanged: {branch.group(0)!r}"
    )


# ── S4-R blind scores (PR #701): the S4 citation rule must carry over ──────────────────────
#
# S4R-PREREG §3 (Scoring): "The same consistent scoring rules recorded in S4 apply", and S4 and
# S4-R are compared on the same 14 questions. QUESTIONS.md §3.1 checks claims "at the PREREG
# SHAs", and S4R-PREREG §3 has every arm read "the repositories at the same SHAs as S4".
# BS1 (precedent, expected to pass). The S4 blind scores forgave a wrong line number. Claims whose
#     citation points past the end of DEPENDENCY-ORDER.md (68 lines at 0c0a3d9) were counted as
#     matched, with no unsupported claim on that question (for example S4 blind B10 Q15, ":142").
# BS2. S4-R's committed scores.jsonl applies the opposite, strict reading to the same pattern
#     (SCORING-NOTES "Sensitivity": B04, B07, B08 and B10 lose 0.08-0.14). The reading that is
#     consistent with S4 is the one SCORING-NOTES reports as "lenient"; scores.jsonl must carry it.
# BS3. Citation checks were made at CEG 0345b074, not at the S4 SHA 0c0a3d9. DEPENDENCY-ORDER.md
#     and DECISION-WORLD-MODEL-OWNERSHIP.md differ between the two (68 vs 69 and 117 vs 121
#     lines; the realization gate reads "S3" at 0c0a3d9 and "S4" at 0345b074).

VERIFY_S4R = CAMPAIGN / "lanes/VERIFY/S4R"
_S4_DEPENDENCY_ORDER_LINES = 68  # DEPENDENCY-ORDER.md at CEG 0c0a3d9, the S4 evidence SHA


def _s4_answers_by_blind_id() -> dict[str, dict[int, str]]:
    out: dict[str, dict[int, str]] = {}
    for rec in _jsonl_records(VERIFY_S4 / "blind.jsonl"):
        if "blind_id" not in rec:
            continue
        parts = re.split(r"(?m)^Q(\d+)\s*$", rec["answer"])
        out[rec["blind_id"]] = {int(parts[i]): parts[i + 1] for i in range(1, len(parts) - 1, 2)}
    return out


@pytest.mark.unit
def test_bs1_s4_counted_out_of_range_line_citations_as_matched() -> None:
    scores = {r["run"]: r for r in _jsonl_records(VERIFY_S4 / "scores.jsonl") if "run" in r}
    forgiven: list[str] = []
    for bid, sections in _s4_answers_by_blind_id().items():
        for q, text in sections.items():
            lines = [int(n) for n in re.findall(r"DEPENDENCY-ORDER\.md:(\d+)", text)]
            if any(n > _S4_DEPENDENCY_ORDER_LINES for n in lines):
                row = scores[bid]
                if row["matched"][q - 1] > 0 and row["unsupported"].get(str(q), 0) == 0:
                    forgiven.append(f"{bid} Q{q}")
    assert "B10 Q15" in forgiven, f"BS1: S4 B10 Q15 (DEPENDENCY-ORDER.md:142) not matched: {forgiven}"
    assert len(forgiven) >= 10, f"BS1: expected S4 to match claims citing past the file's end: {forgiven}"


@pytest.mark.unit
def test_bs2_s4r_scores_apply_the_s4_citation_rule() -> None:
    import json

    notes = (VERIFY_S4R / "SCORING-NOTES.md").read_text(encoding="utf-8")
    row = next(line for line in notes.splitlines() if line.startswith("| lenient |"))
    consistent = [float(x) for x in row.strip("| ").split("|")[1:]]
    committed = [
        json.loads(line)["correctness"]
        for line in (VERIFY_S4R / "scores.jsonl").read_text(encoding="utf-8").splitlines()
        if '"run"' in line
    ]
    assert committed == consistent, (
        "BS2: S4R-PREREG §3 applies the scoring rules recorded in S4, and S4 matched claims whose "
        "only defect was the line number (BS1). scores.jsonl holds the strict reading instead: "
        f"committed {committed}, S4-consistent {consistent}"
    )


@pytest.mark.unit
def test_bs3_citations_are_checked_at_the_s4_evidence_sha() -> None:
    notes = (VERIFY_S4R / "SCORING-NOTES.md").read_text(encoding="utf-8")
    method = notes.split("**Source reference.**", 1)[1].split("\n- **", 1)[0]
    assert "0c0a3d9" in method, (
        "BS3: QUESTIONS.md §3.1 checks claims at the PREREG SHAs and S4R-PREREG §3 keeps every arm "
        "on the S4 SHAs (CEG 0c0a3d9). The citation checks name a different reference: "
        f"{' '.join(method.split())[:200]}"
    )


# ── S3 evaluation (PR #672) ────────────────────────────────────────────────────
#
# G1. FIRST-PROOF §5 W1 requires that, once DQ-3 is decided, "C1 passes the executable_now gate,
#     and its readiness dimension becomes known" (PREREG §2.2 W1(b)). On this snapshot C1's
#     readiness stays unknown; RESULT.md E3 says so. The integration test then asserts that
#     readiness stays unknown, which encodes the opposite of the pre-registered consequence. The S3
#     exit ("Every witness meets its pre-registered consequence", SUCCESSOR-CAMPAIGN §S3) is
#     therefore not met. The auditor does not prescribe the repair: whether readiness evidence for
#     C1 exists in a campaign record is not the auditor's call, and inventing it is forbidden.
# G2. The caller-side reproduction record must carry the effective weights (FIRST-PROOF §6 GAP-4)
#     and the Neo4j image digest (VERIFY REPLAY.md:35). REPRODUCTION.json has neither. The image
#     tag is there, and the digest appears only in RESULT.md prose.

S3_LANE = CAMPAIGN / "lanes/S3"


# D9 = A (operator, 2026-12-04 17:55 ET): merge with W1(b) recorded NOT MET. Only W1(b) is a strict
# expected failure; every other witness and every other part of W1 still asserts.
W1B_XFAIL_REASON = (
    "condition: no committed campaign record states C1's readiness, so W1(b) is NOT MET on the S2 "
    "snapshot; requirement preserved unchanged: FIRST-PROOF §5 W1(b) / PREREG §2.2 W1(b) (C1's "
    "readiness becomes known once DQ-3 is decided); removal trigger: that record lands, this test "
    "then XPASSes red under strict=True and this xfail must be removed (operator decision D9 = A)"
)


def _witness_rows() -> dict[str, str]:
    result = (S3_LANE / "RESULT.md").read_text(encoding="utf-8")
    rows = {m.group(1): line for line in result.splitlines() if (m := re.match(r"^\| (W[1-7]) ", line))}
    assert sorted(rows) == [f"W{i}" for i in range(1, 8)], sorted(rows)
    return rows


def _w1_parts() -> dict[str, str]:
    text = _witness_rows()["W1"].replace("*", "").lower()
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"\(([a-e])\) ([^.(]*)", text)}


@pytest.mark.unit
def test_g1_every_witness_except_w1b_meets_its_pre_registered_consequence() -> None:
    rows = _witness_rows()
    unmet = [w for w, row in rows.items() if w != "W1" and "not met" in row.lower()]
    assert unmet == [], f"G1: S3 exit needs every witness met (SUCCESSOR §S3); not met: {unmet}"
    parts = _w1_parts()
    assert sorted(parts) == ["a", "b", "c", "d", "e"], parts
    assert all(parts[p].startswith("holds") for p in "acde"), parts


@pytest.mark.unit
@pytest.mark.xfail(strict=True, reason=W1B_XFAIL_REASON)
def test_g1_w1b_meets_its_pre_registered_consequence() -> None:
    assert _w1_parts()["b"].startswith("holds"), f"G1: W1(b) NOT MET: {_w1_parts()['b']}"


@pytest.mark.unit
def test_g1_result_records_w1b_not_met_and_claims_no_complete_conformance() -> None:
    text = " ".join((S3_LANE / "RESULT.md").read_text(encoding="utf-8").replace("*", "").split()).lower()
    assert _w1_parts()["b"].startswith("not met"), "RESULT.md must state W1(b) NOT MET"
    claims = ("complete s3 conformance", "s3 exit is met", "s3 exit met", "all witnesses hold", "every witness holds")
    assert [c for c in claims if c in text] == [], "RESULT.md must not claim complete S3 conformance"
    assert re.search(r"c0[^.]*only (intervention with )?known effort", text), (
        "RESULT.md must say C0 leads because it alone has known effort"
    )
    assert re.search(r"not (because|evidence)[^.]*negative[^.]*utility", text), (
        "RESULT.md must say C0 leading is not evidence that C1-C3 have negative utility"
    )


@pytest.mark.unit
def test_g2_reproduction_record_carries_effective_weights_and_image_digest() -> None:
    import json

    record = json.loads((S3_LANE / "REPRODUCTION.json").read_text(encoding="utf-8"))
    missing = [key for key in ("effective_weights", "image_digest") if key not in record]
    assert missing == [], f"G2: REPRODUCTION.json lacks {missing} (FIRST-PROOF §6 GAP-4; VERIFY REPLAY.md:35)"
    weights = record["effective_weights"]
    assert set(weights) == {"w_reach", "w_readiness", "w_effort"}, weights
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", record["image_digest"]), record["image_digest"]


from tests.integration.test_l9_org_s3_evaluation import _rows as _s3_rows  # noqa: E402
from tests.integration.test_l9_org_s3_evaluation import _run as _s3_run  # noqa: E402
from tests.integration.test_l9_org_s3_evaluation import engine  # noqa: E402,F401  (the S3 lane's fixture)


@pytest.mark.integration
async def test_g1_real_graph_w1_makes_c1_eligible(engine: Any) -> None:  # noqa: F811
    """FIRST-PROOF §5 W1(a) on the real graph: with DQ-3 decided, C1 passes the executable_now gate."""
    c1 = _s3_rows(await _s3_run("w1"), "executable_now")["C1"]
    assert c1["eligible"] is True
    assert c1["failed_gates"] == []


@pytest.mark.integration
@pytest.mark.xfail(strict=True, reason=W1B_XFAIL_REASON)
async def test_g1_real_graph_w1_makes_c1_readiness_known(engine: Any) -> None:  # noqa: F811
    """FIRST-PROOF §5 W1(b) on the real graph: with DQ-3 decided, C1's readiness dimension becomes known."""
    c1 = _s3_rows(await _s3_run("w1"), "executable_now")["C1"]
    assert c1["dimension_known"]["readiness"] is True, "G1: W1(b) NOT MET: C1's readiness stays unknown"


# ── VERIFY S4-R prep (PR #689): the blind seal must hold against the scorer ─────────────────────
#
# The auditor checked the prep against the admitted S4R-PREREG and the CTO's checks:
# - The PREREG diff is the status line only (admission D18 = A).
# - Nothing under lanes/VERIFY/S4/ changed, and no question-consuming run exists.
# - S4R/baseline14.py reproduces S4R/baseline14.jsonl byte for byte from S4's frozen scores and
#   sealed map. The auditor's own 14-question medians agree: i 0.968, ii 0.962, iii 0.838,
#   iv 0.908.
#
# B1. S4R/blind.py reuses S4/blind.py relabel unchanged. relabel writes the opaque answers and the
#   sealed map into the same blind.jsonl. That is the file the scorer reads, so the seal does not
#   hold against the scorer: arm identity is one line below the answers. QUESTIONS §3 requires the
#   score to be blind to arm identity. Whatever file carries the blind answers must not carry the
#   map. The map can be committed before scoring as a digest, and revealed after.

_S4R_DIR = Path(__file__).resolve().parents[2] / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4R"


@pytest.mark.unit
def test_s4r_b1_the_file_holding_blind_answers_names_no_arm(tmp_path: Path) -> None:
    import importlib.util
    import json

    spec = importlib.util.spec_from_file_location("s4r_blind_audit", _S4R_DIR / "blind.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    s4 = module.s4
    labels = ["i-1", "ii-1", "iii-1", "iv-1"]
    meta = json.dumps({"_l9_meta": {"status": "active"}})
    runs = [json.dumps({"run": run, "answer": f"Q1\n- an answer from run {n}"}) for n, run in enumerate(labels)]
    (tmp_path / "runs.jsonl").write_text("\n".join([meta, *runs]) + "\n", encoding="utf-8")
    original = s4.HERE
    s4.HERE = tmp_path
    try:
        s4.relabel()
    finally:
        s4.HERE = original
    leaking = {}
    for path in sorted(p for p in tmp_path.iterdir() if p.name != "runs.jsonl"):
        text = path.read_text(encoding="utf-8")
        if '"answer"' in text:
            named = sorted(label for label in labels if f'"{label}"' in text)
            if named:
                leaking[path.name] = named
    assert leaking == {}, (
        f"B1: the blind-answer file also maps blind ids to arms {leaking}; the scorer reading the "
        "answers can read arm identity (QUESTIONS §3)"
    )


# B2. S4R/blind.py masks CEG-only response field names before relabelling (CTO note on #689). The
#   mask misses three of them. `\bevidence_refs\b` does not match inside evidence_refs_dropped
#   (#686, #690). The GAP-4 coordinates served_revision and spec_digest (#684) are masked only in
#   the dotted form evaluation.<field>. A CEG-bearing answer that names them, as an answer about Q10
#   would, still reveals its arm.


@pytest.mark.unit
@pytest.mark.parametrize(
    "field",
    ["evidence_refs_dropped", "served_revision", "spec_digest"],
)
def test_s4r_b2_every_ceg_only_response_field_is_masked(field: str) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(f"s4r_blind_b2_{field}", _S4R_DIR / "blind.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    masked = module.mask(f"Q10\n- the match response carries `{field}` and {field} for each row")
    assert field not in masked, f"B2: the CEG-only field name {field!r} survives masking: {masked!r}"


# B3 (#695, at GO). S4-R serves the l9-org-r pack. Its Intervention nodes carry properties that exist
#   nowhere at the S4 read SHAs: reach_modelled, reach_modelled_ref, reach_evidence_ref and
#   record_evidence_ref (#688, #692; CEG 0c0a3d9 has none). Every row's `candidate` map in an arm
#   iii/iv response shows them. Only a CEG-bearing arm can name one, so each is an arm tag. The GO
#   mask covers l9-org-r, curated: refs, e_ ids and the spec digest, but not these names.


@pytest.mark.unit
@pytest.mark.parametrize(
    "field",
    ["reach_modelled", "reach_modelled_ref", "reach_evidence_ref", "record_evidence_ref"],
)
def test_s4r_b3_s2r_only_candidate_properties_are_masked(field: str) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(f"s4r_blind_b3_{field}", _S4R_DIR / "blind.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    masked = module.mask(f"Q14\n- C0 carries `{field}` and {field}: true on its candidate")
    assert field not in masked, f"B3: the S2R-only property name {field!r} survives masking: {masked!r}"


# B4 (#695 at 0b32b9b). The auditor ran VERIFY's own replay_s2r.py on a testcontainers Neo4j. It
#   collected every key and string value in the real S2R match responses, under the recorded run
#   flags, and checked each against the five S4-SHA checkouts: CEG 0c0a3d9, Gate 1b599af,
#   EIE 856901f, Topology 1adca2d and Meta 540e13f. 36 are absent from all five, and 13 of those
#   survive mask(). Only a CEG-bearing arm can name them, so each is an arm tag. None of them
#   appears in QUESTIONS.md's key, so masking costs no key match. VERIFY's own sweep names six of
#   them as pending a CTO answer. The other seven are new: OBJ-1, REQUIRES_DECISION, the gate name
#   required_decisions_decided and its reason text, no_intervention, and the two curated
#   record_ref paths.

_B4_S2R_ONLY = [
    "downstream_reach",
    "effort_efficiency",
    "intervention_id",
    "intervention_kind",
    "objective_id",
    "source_class",
    "OBJ-1",
    "REQUIRES_DECISION",
    "required_decisions_decided",
    "no_intervention",
    "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md#2-candidates",
    "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S1/EVIDENCE.md#modelling-lane-local-decisions",
]


@pytest.mark.unit
@pytest.mark.parametrize("token", _B4_S2R_ONLY)
def test_s4r_b4_every_s2r_only_response_token_is_masked(token: str) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("s4r_blind_b4", _S4R_DIR / "blind.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    masked = module.mask(f"Q13\n- the response names {token} for C1")
    assert token not in masked, f"B4: the S2R-only response token {token!r} survives masking: {masked!r}"


# ── VERIFY S4-R RESULT (PR #695): reproducible, and every deviation disclosed ───────────────────
#
# R1 (confirmation, expected to pass). S4R/result.py reproduces S4R/result.jsonl from the merged
#    scores, the ledger and the revealed map, and the verdict is "no demonstrated leverage".
# R2. S4R-PREREG §3 (Scoring): the relabel seed "is committed with the sealed map before any scoring,
#    as in S4". S4 committed the map itself inside S4/blind.jsonl. S4-R committed only the map's
#    sha256 (CTO answer on #689, recorded in protocol.jsonl) and revealed the map after scoring.
#    That is a deviation from the pre-registered text, and S4R-RESULT §8 must list it.

S4R_DIR = CAMPAIGN / "lanes/VERIFY/S4R"
S4R_RESULT = CAMPAIGN / "lanes/VERIFY/S4R-RESULT.md"


@pytest.mark.unit
def test_r1_result_py_reproduces_result_jsonl() -> None:
    import contextlib
    import importlib.util
    import io

    spec = importlib.util.spec_from_file_location("s4r_result", S4R_DIR / "result.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        module.main()
    out = buffer.getvalue()
    committed = (S4R_DIR / "result.jsonl").read_text(encoding="utf-8").split("\n", 1)[1]
    assert out == committed, "R1: S4R/result.py output differs from the committed S4R/result.jsonl"
    assert out.splitlines()[-1] == '{"kind": "verdict", "claim_rule": "no demonstrated leverage"}'


@pytest.mark.unit
def test_r2_result_discloses_the_digest_only_seal() -> None:
    text = S4R_RESULT.read_text(encoding="utf-8")
    deviations = text.split("## 8. Deviations from the pre-registration", 1)[1]
    assert re.search(r"digest|sha256", deviations, re.IGNORECASE), (
        "R2: S4R-PREREG §3 commits the seed 'with the sealed map before any scoring, as in S4'; S4-R committed "
        "only the map's digest before scoring (CTO answer on #689). S4R-RESULT §8 does not list that deviation."
    )


# ── SCE-W5 (PR #682): workflow-spec.yaml against the admitted l9.workflow-spec/v1 schema ────────
#
# The auditor re-ran Stage 1 (passes.validate.validate_seed) at SCE main e0f9e67 and 6bc49d8. It
# passes. It also checked every implementation_evidence path::symbol (all exist), the admission
# order per handler, the ingress fields, and D-4/D-9. Stage 1 checks only six top-level keys. The
# admitted schema the file names (SCE authority/admitted/semantic-compiler-foundation/semantics/
# workflow_spec.schema.yaml, artifact l9.schema/workflow-spec@1) requires more. W5-1 checks those
# required fields.
#
# W5-1. workflow.calculus_ref is required. The file omits it, so the schema's semantic rule
#   calculus_ref_must_resolve has nothing to resolve, and blank_or_omitted_values_must_not_be_
#   silently_defaulted is breached. The calculus it would name exists: SCE workflow_calculus.yaml
#   declares artifact_id l9.workflow-calculus/global@1, and SCE's own workflow-spec.yaml binds it.

_W5_WORKFLOW_SPEC = Path(__file__).resolve().parents[2] / "workflow-spec.yaml"
# Copied from l9.schema/workflow-spec@1 (SCE e0f9e67 and 6bc49d8; identical at both).
_W5_REQUIRED = {
    "": ["schema", "workflow", "purpose", "authority", "inputs", "preconditions", "state_machine",
         "passes", "transitions", "failure_semantics", "recovery", "outputs", "receipts",
         "validation", "provenance", "unknowns"],
    "workflow": ["id", "name", "version", "status", "semantic_owner", "calculus_ref"],
    "purpose": ["statement"],
    "state_machine": ["initial_state", "terminal_states", "states"],
    "unknowns": ["material", "non_material"],
}  # fmt: skip


@pytest.mark.unit
def test_w5_1_workflow_spec_carries_every_field_its_admitted_schema_requires() -> None:
    import yaml

    spec = yaml.safe_load(_W5_WORKFLOW_SPEC.read_text(encoding="utf-8"))
    assert spec["schema"] == "l9.workflow-spec/v1"
    missing = [
        f"{section}.{field}" if section else field
        for section, fields in _W5_REQUIRED.items()
        for field in fields
        if field not in (spec.get(section) if section else spec)
    ]
    assert missing == [], (
        f"W5-1: workflow-spec.yaml omits fields l9.schema/workflow-spec@1 requires: {missing}; "
        "Stage 1 validate_seed checks only six keys, so it passes regardless"
    )


# ── CONTRACT-EVALUATION (PR #704): the model and the schema declare one scoring_meta ─────────────
#
# CE1. handle_match always sets scoring_meta.raw_max and raw_min to finite floats (engine/handlers.py,
#      both branches; 0.0 when no score is finite), and match-response.schema.yaml declares them
#      `type: number`, so null is refused. MatchResponse's ScoringMeta declares `float | None`, so the
#      model admits a null the engine never emits and the schema refuses: the two contracts differ.


@pytest.mark.unit
@pytest.mark.parametrize("bound", ["raw_max", "raw_min"])
def test_ce1_scoring_meta_bounds_are_numbers_in_model_and_schema(bound: str) -> None:
    from pydantic import ValidationError as PydanticValidationError

    from engine.models.payloads import ScoringMeta
    from tests.fixtures.match_response_contract import _SCHEMA, _load_yaml

    meta = {"weights_used": {}, "normalization_applied": False, "raw_max": 0.0, "raw_min": 0.0, bound: None}
    declared = _load_yaml(_SCHEMA)["properties"]["scoring_meta"]["properties"][bound]
    assert declared["type"] == "number", f"schema declares {bound} as {declared}"
    with pytest.raises(PydanticValidationError, match=bound):
        ScoringMeta.model_validate(meta)


# ── HYGIENE-642 (PR #723): a tool output is owner-only after every write ─────────────────────────
#
# HY1. tools/path_policy.write_text_no_follow now passes 0o600 to os.open, but a mode argument only
#      applies when O_CREAT creates the file. A report the tools rewrite on every run (spec_extract's
#      spec_checklist.json, the bench JSON) that already exists from before #642 keeps its old,
#      group/world-readable mode, because the writer truncates and rewrites it in place.


@pytest.mark.unit
def test_hy1_a_rewritten_output_is_owner_only(tmp_path: Path) -> None:
    from tools import path_policy

    existing = tmp_path / "summary.json"
    existing.write_text("old", encoding="utf-8")
    existing.chmod(0o644)  # as an output created before #642 would be
    path_policy.write_text_no_follow(tmp_path, "summary.json", "payload")
    assert existing.read_text(encoding="utf-8") == "payload"
    mode = existing.stat().st_mode & 0o777
    assert mode == 0o600, f"HY1: a rewritten tool output keeps mode {oct(mode)}; #642 requires owner-only"


# ── SCANNER-CLASSIFY (PR #725): a clean scan's counts must agree with what it lists ───────────────
#
# SC1. ggshield v1.53.0 (verticals/secret/output/secret_json_output_handler.py) sets each collection's
#      `total_incidents` to the number of incidents it lists under `entities_with_incidents`
#      (len of each result's ignore-sha groups) plus its nested scans' totals. A report whose
#      `total_incidents` exceeds the incidents it lists therefore names findings that cannot be
#      checked for `ignore_reason`; _unignored_incidents counts only listed incidents and calls such
#      a report SCANNED_CLEAN. Fail closed: it is not the schema's shape.


@pytest.mark.unit
@pytest.mark.parametrize(
    "report",
    [
        '{"total_incidents": 2}',
        '{"total_incidents": 1, "entities_with_incidents": []}',
        '{"total_incidents": 0, "scans": [{"total_incidents": 5}]}',
    ],
)
def test_sc1_unlisted_incidents_are_not_a_clean_scan(report: str) -> None:
    from tools.scanner_outcomes import GitGuardianOutcome, classify_gitguardian

    result = classify_gitguardian(key_present=True, exit_code=0, output="", report=report)
    assert result.outcome is not GitGuardianOutcome.SCANNED_CLEAN, (
        f"SC1: {report} counts incidents it does not list, so none can be shown ignored; got {result}"
    )


# ── GR-KNOWN (PR #687): abstained rows leave the ranking, and every ranking-derived field ───────
#
# The auditor re-ran the lane's tests on real Neo4j. They pass, and the integration tests fail at
# the test-first commit 849bb44. Flags off reproduces the S3 record. Abstained rows keep their
# partial score, get rank null and eligible false, and sit after the ranked rows. total_candidates
# counts ranked rows only.
#
# K1. The ranking-derived pareto metadata is computed before abstention is applied, so it still
#   covers the abstained rows. On the S2 snapshot (strategic_unblock, max unknown weight 0.4):
#   total_candidates is 1, but pareto.total_candidates is 4 and pareto.non_dominated_ids names C1
#   and C2, rows the same response reports as abstained for insufficient evidence. That is the
#   F-S4-2 failure in another field: unknown utility treated as comparable. Gate-excluded rows, the
#   model the spec names for abstained rows, never enter the pareto front.


@pytest.mark.integration
async def test_k1_abstained_rows_stay_out_of_the_pareto_front(engine: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from engine.config.settings import settings

    monkeypatch.setattr(settings, "match_knownness_abstain_enabled", True)
    monkeypatch.setattr(settings, "match_knownness_max_unknown_weight", 0.4)
    result = (await _s3_run("base"))["strategic_unblock"]
    abstained = {r["candidate"]["intervention_id"] for r in result["candidates"] if r.get("abstained")}
    assert abstained, "the S2 snapshot must abstain some rows at 0.4 for this check to bite"
    pareto = result.get("pareto") or {}
    leaked = sorted(abstained & set(pareto.get("non_dominated_ids", [])))
    assert leaked == [], f"K1: pareto.non_dominated_ids names abstained rows {leaked}"
    assert pareto.get("total_candidates", result["total_candidates"]) == result["total_candidates"], (
        f"K1: pareto.total_candidates {pareto.get('total_candidates')} counts abstained rows; "
        f"total_candidates is {result['total_candidates']}"
    )


# ── R3 part 3 (PR #692): every known dimension cites a lowered record on the real S2R snapshot ───
#
# CTO ruling: row-level refs alone do not meet S4R-PREREG R3 ("for each dimension with a known
# value"). C0's known reach (its declared no-intervention record) and known effort (its curated
# record) each need a dimension-level ref that resolves to a lowered record.
#
# P1. #692 adds the mechanism (evidence_edges.properties) but declares it nowhere in the
#   repository: its only test serves a temporary copy of the frozen l9-org pack. Nothing gives
#   l9-org-r's interventions a namespaced record ref to cite either. Their stored record fields
#   (record_ref, reach_modelled_ref) are paths such as docs/...md#..., which the mechanism would drop
#   as non-namespaced. So on the real S2R snapshot C0 still cites nothing for downstream_reach or
#   effort_efficiency. This test is the S2R assertion the spec requires.


@pytest.mark.integration
async def test_p1_every_known_dimension_cites_a_lowered_record_on_s2r(
    neo4j_container: dict[str, str], graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    from engine.boot import GraphLifecycle
    from engine.config.settings import settings
    from engine.models.payloads import ENTITY_REF_PATTERN
    from engine.state import get_state
    from tests.integration import test_l9_org_s2r_reach as s2r

    tenant = s2r.lower.TENANT
    (tmp_path / tenant).mkdir()
    shutil.copy(_DESIGN_PACKS / tenant / "spec.yaml", tmp_path / tenant / "spec.yaml")
    await graph_driver.execute_query(
        cypher=f"CREATE OR REPLACE DATABASE `{tenant}` WAIT", parameters={}, database="system"
    )
    flags = {*s2r.w.FLAGS, "match_edge_evidence_refs_enabled", "match_dimension_evidence_edges_enabled"}
    for name, value in {
        "neo4j_uri": neo4j_container["uri"],
        "neo4j_username": neo4j_container["user"],
        "neo4j_password": neo4j_container["password"],
        "domains_root": tmp_path,
        "gds_enabled": False,
        "sdk_participation_enabled": True,
        "init_schema_at_boot_enabled": True,
        **dict.fromkeys(flags, True),
    }.items():
        monkeypatch.setattr(settings, name, value)
    get_state().reset()
    lifecycle = GraphLifecycle()
    await lifecycle.startup()
    try:
        await s2r._materialize(tenant, s2r._jsonl(s2r.S2R / "batches.jsonl"))
        evaluation = await s2r._evaluate(tenant)
    finally:
        await lifecycle.shutdown()
        get_state().reset()
    lowered = (s2r.S2R / "batches.jsonl").read_text(encoding="utf-8")
    uncited: list[str] = []
    for direction, rows in evaluation.items():
        for cid, row in sorted(rows.items()):
            if not row["eligible"]:
                continue
            refs = {c["feature_id"]: c.get("evidence_refs") or [] for c in row["feature_contributions"]}
            for dimension, known in sorted(row["dimension_known"].items()):
                cited = [r for r in refs.get(dimension, []) if re.fullmatch(ENTITY_REF_PATTERN, r) and r in lowered]
                if known and not cited:
                    uncited.append(f"{direction}/{cid}/{dimension}")
    assert uncited == [], f"P1: known dimensions with no dimension-level ref to a lowered record: {uncited}"


# ── GR-1 subgraph (PR #706): a withdrawn edge is counted once ─────────────────────────────────────
#
# SG1. FEATURE_GATES "Subgraph read": withdrawn edges "are never traversed; withdrawn_skipped counts
#      them". Each hop counts the withdrawn edges at its frontier (count(DISTINCT r) per hop), but no
#      count is kept across hops. With direction "both", a withdrawn edge whose two endpoints are both
#      reached, at different hops, is counted once from each endpoint. Live edges are deduplicated
#      across hops (edges_seen); withdrawn ones are not.

_SG1_GRAPH = """
CREATE (a:OrbitalDepot {depot_id: 'A', _tenant: $t}), (b:OrbitalDepot {depot_id: 'B', _tenant: $t}),
       (c:OrbitalDepot {depot_id: 'C', _tenant: $t}),
       (a)-[:RESUPPLIED_BY {_tenant: $t, _withdrawn: true}]->(b),
       (a)-[:RESUPPLIED_BY {_tenant: $t}]->(c), (c)-[:RESUPPLIED_BY {_tenant: $t}]->(b)
"""


@pytest.mark.integration
async def test_sg1_a_withdrawn_edge_is_counted_once(
    engine_deps: Any, graph_driver: Any, domain_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_subgraph

    tenant = "orbital-logistics"
    monkeypatch.setattr(settings, "subgraph_read_enabled", True)
    await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=tenant)
    await graph_driver.execute_write(cypher=_SG1_GRAPH, parameters={"t": tenant}, database=tenant)
    try:
        result = await handle_subgraph(
            tenant,
            {
                "subject_label": "OrbitalDepot",
                "subject_id": "A",
                "edge_types": ["RESUPPLIED_BY"],
                "direction": "both",
                "max_hops": 3,
            },
        )
    finally:
        await graph_driver.execute_write(cypher="MATCH (n) DETACH DELETE n", parameters={}, database=tenant)
    assert [(n["id"], n["hop"]) for n in result["nodes"]] == [("C", 1), ("B", 2)]
    assert result["withdrawn_skipped"] == 1, (
        f"SG1: one withdrawn edge (A-B), reported as {result['withdrawn_skipped']}: it is counted again from B"
    )


# ── RECON (PR #673, operator D10 = B / D8 = B) ─────────────────────────────────
#
# The auditor checked every CEG and EIE file:line citation in DECISION-RECONCILIATION-D15-D19.md
# against CEG main 290e58a, #666 at 1667ab5 and EIE main 3c58141, #544 ad0ea18, #548 5b9e1fd,
# #549 78871f2 and #535 3529aac. All of them hold, and EIE decisions.json holds D1-D13 only.
# H1. The RECON brief requires the EIE-side corrections to include PR #548's title "(D19 A)". The
#     file lists #548's files and EIE CENSUS.md:18, but not the PR title itself, which a merge
#     would carry into EIE's history.

RECON = (
    Path(__file__).resolve().parents[2]
    / "docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/DECISION-RECONCILIATION-D15-D19.md"
)


@pytest.mark.unit
def test_h1_recon_lists_the_eie_548_title_correction() -> None:
    text = RECON.read_text(encoding="utf-8")
    items = text[text.index("## Items for the EIE CTO") :].split("\n## ", 1)[0]
    assert re.search(r"#548[^\n]*\btitle\b|\btitle\b[^\n]*#548", items), (
        "H1: the EIE CTO items must name the correction of PR #548's title '(D19 A)' (operator D8 = B)"
    )


@pytest.mark.unit
def test_h2_recon_claims_no_admission() -> None:
    """No line of the reconciliation asserts a joint admission as fact."""
    text = " ".join(RECON.read_text(encoding="utf-8").split()).lower()
    asserted = re.findall(r"(?<!\")(?<!not )(?<!never )admitted on both sides(?![^\"]*\")", text)
    assert asserted == [], asserted


# ── GR-EVREF B (PR #690): edge evidence is declared on l9-org-r and scoped to the row ────────────
#
# CTO ruling on #686/#690: a row's refs come only from edges on the paths bound to that row. If
# #686's row-level field over-collects, that is a finding on #690.
#
# E1. The spec declares evidence_edges on l9-org-r only, with the frozen l9-org untouched. #690
#   declares it nowhere in the repository: its integration test adds it to a temporary copy of the
#   frozen l9-org pack. l9-org-r, the pack S4-R evaluates, declares no dimension with
#   evidence_edges. So R3 has no declared evidence on the S4-R pack.
# E2. #686's row-level evidence_refs (match_edge_evidence_refs_enabled) cite, for a request bound
#   to OBJ-1, C3's ADVANCES edge to OBJ-2. That edge is on no path bound to the row.
# E3. A dimension's evidence walk takes any declared edge in any order. It does not re-apply the
#   dimension's own path filters. downstream_reach counts only paths through an *open* finding,
#   yet the walk cites the RESOLVES and BLOCKS edges through a closed finding, which contribute
#   nothing to the value.

_DESIGN_PACKS = Path(__file__).resolve().parents[2] / "tests/fixtures/design_packs"


@pytest.mark.unit
def test_e1_evidence_edges_are_declared_on_l9_org_r_only() -> None:
    import yaml

    def declaring(pack: str) -> list[str]:
        spec = yaml.safe_load((_DESIGN_PACKS / pack / "spec.yaml").read_text(encoding="utf-8"))
        return sorted(d["name"] for d in spec["scoring"]["dimensions"] if d.get("evidence_edges"))

    assert declaring("l9-org") == [], "the frozen l9-org pack must stay untouched"
    assert declaring("l9-org-r"), "E1: l9-org-r (the S4-R pack) declares no dimension with evidence_edges"


async def _evref_tenant(graph_driver: Any, tmp_path: Path, mutate: Any) -> None:
    """Serve the frozen l9-org pack, changed by ``mutate``, as tenant l9-org on a fresh database."""
    import yaml

    from engine.config.loader import DomainPackLoader
    from engine.handlers import init_dependencies
    from engine.state import get_state

    await graph_driver.execute_query(
        cypher="CREATE OR REPLACE DATABASE `l9-org` WAIT", parameters={}, database="system"
    )
    spec = yaml.safe_load((_DESIGN_PACKS / "l9-org" / "spec.yaml").read_text(encoding="utf-8"))
    (tmp_path / "l9-org").mkdir()
    (tmp_path / "l9-org" / "spec.yaml").write_text(yaml.safe_dump(mutate(spec)))
    get_state().reset()
    init_dependencies(graph_driver, DomainPackLoader(config_path=str(tmp_path)))


@pytest.mark.integration
async def test_e2_row_refs_come_only_from_edges_bound_to_the_row(
    graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib

    from engine.config.settings import settings
    from engine.state import get_state

    try:
        row_level = importlib.import_module("tests.integration.test_match_edge_evidence_refs")
    except ImportError:
        pytest.fail("E2: this branch does not carry #686's row-level evidence_refs (merge main to adopt and scope it)")
    await _evref_tenant(graph_driver, tmp_path, row_level._advances_by_relationship_sync)
    monkeypatch.setattr(settings, "match_edge_evidence_refs_enabled", True)
    try:
        await row_level._graph()
        rows = await row_level._rows()  # the request binds objective OBJ-1
    finally:
        get_state().reset()
    assert "controlled:advances:C3-other" not in rows["C3"]["evidence_refs"], (
        "E2: the row cites C3's ADVANCES edge to OBJ-2, which is on no path bound to an OBJ-1 request: "
        f"{rows['C3']['evidence_refs']}"
    )


@pytest.mark.integration
async def test_e3_dimension_refs_respect_the_dimensions_own_path_filters(
    graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_match, handle_sync
    from engine.state import get_state
    from tests.integration import test_dimension_evidence_edges as dim_level

    def declare(spec: dict[str, Any]) -> dict[str, Any]:
        for dimension in spec["scoring"]["dimensions"]:
            if dimension["name"] == "downstream_reach":
                dimension["evidence_edges"] = dim_level.REACH_EDGES
        return spec

    for flag in dim_level.w.FLAGS:
        monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(settings, "match_dimension_evidence_edges_enabled", True)
    await _evref_tenant(graph_driver, tmp_path, declare)
    edge = dim_level._edge
    batches = [
        ("objectives", [{"objective_id": "OBJ-1"}]),
        ("interventions", [{"intervention_id": "C1", "objective_id": "OBJ-1", "intervention_kind": "change"}]),
        ("findings", [{"finding_id": "F-OPEN", "finding_state": "open"}, {"finding_id": "F-CLOSED", "finding_state": "closed"}]),
        ("capabilities", [{"capability_id": "CAP-A"}, {"capability_id": "CAP-B"}]),
        ("resolves", [edge("C1", "F-OPEN", "controlled:resolves:open"), edge("C1", "F-CLOSED", "controlled:resolves:closed")]),
        ("blocks", [edge("F-OPEN", "CAP-A", "controlled:blocks:open"), edge("F-CLOSED", "CAP-B", "controlled:blocks:closed")]),
    ]  # fmt: skip
    try:
        for entity_type, batch in batches:
            result = await handle_sync("l9-org", {"entity_type": entity_type, "batch": batch})
            assert result["status"] == "success", result
        request = {"query": {"objective_id": "OBJ-1"}, "match_direction": "strategic_unblock", "top_n": 10}
        result = await handle_match("l9-org", request)
    finally:
        get_state().reset()
    (row,) = [r for r in result["candidates"] if r["candidate"]["intervention_id"] == "C1"]
    (reach,) = [c for c in row["feature_contributions"] if c["feature_id"] == "downstream_reach"]
    assert reach["evidence_refs"] == ["controlled:blocks:open", "controlled:resolves:open"], (
        "E3: downstream_reach counts only paths through an open finding, but its evidence cites the "
        f"closed finding's edges too: {reach['evidence_refs']}"
    )


# ── CONTRACT-ENVELOPE (PR #707): only an admitted contract-form request gets the envelope ─────────
#
# CV1. The flag's contract (settings.py, FEATURE_GATES): the envelope is added to "a match answering a
#      contract-form request (one admitted as MatchRequest)". handle_match keys it on the raw payload
#      having a string `contract_version`. With match_request_contract_admission off, such a payload
#      is not admitted as MatchRequest: _match_request_as_legacy returns it unchanged, and a legacy
#      payload carrying a stray `contract_version` runs as legacy, yet the response echoes that
#      unvalidated value as `contract_version` and gains the other envelope fields.


@pytest.mark.integration
@pytest.mark.asyncio
async def test_cv1_an_unadmitted_payload_gets_no_envelope(
    engine_deps: Any, graph_driver: Any, clean_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import handle_match
    from tests.integration.test_match_response_contract_flags import DEPOTS, ORBITAL, REQUEST, SEED

    await graph_driver.execute_write(cypher=SEED, parameters={"batch": DEPOTS}, database=ORBITAL)
    monkeypatch.setattr(settings, "match_response_contract_envelope_enabled", True)
    monkeypatch.setattr(settings, "match_request_contract_admission", False)
    response = await handle_match(ORBITAL, {**REQUEST, "contract_version": "not-a-contract"})
    leaked = {k: response[k] for k in ("contract_version", "domain", "model_version") if k in response}
    assert leaked == {}, f"CV1: a request not admitted as MatchRequest got the contract envelope: {leaked}"


# ── OUTCOME-BIND (PR #700): a keyed replay cannot silently change the binding ──────────────────
#
# OB1. With a caller-supplied outcome_id (FEEDBACK-IDEMP-01) the outcome write is a MERGE whose
#   binding fields are set ON CREATE only. The replay check compares match_id, candidate_id,
#   outcome, tenant and (CEG-15) the direction, but not evaluation_id or spec_digest. A replay that
#   cites another evaluation is reported as a successful replay while the node keeps the first
#   binding, so the caller is told an outcome is bound to an evaluation it is not bound to. The
#   handler already refuses a replay that changes the direction ("a replay cannot change it"). A
#   replay that changes the evaluation it cites should be refused the same way, never accepted
#   silently.


@pytest.mark.integration
async def test_ob1_a_keyed_replay_citing_another_evaluation_is_refused(
    engine_deps: Any, graph_driver: Any, clean_db: Any, domain_loader: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.config.settings import settings
    from engine.handlers import EngineError, handle_outcomes

    orbital = "orbital-logistics"
    monkeypatch.setattr(settings, "outcome_evaluation_binding_enabled", True)
    await graph_driver.execute_write(
        cypher="MERGE (a:OrbitalDepot {entity_id: $aid})", parameters={"aid": "cand-ob1"}, database=orbital
    )
    _spec, revision = domain_loader.load_domain_revision(orbital)
    served = f"sha256:{revision['sha256']}"
    base = {"outcome_id": "ob1-outcome", "match_id": "q_0123456789ab", "candidate_id": "cand-ob1", "outcome": "success"}
    first = await handle_outcomes(orbital, {**base, "evaluation_id": "e_" + "a" * 64, "spec_digest": served})
    assert first["status"] == "recorded", first
    replay = None
    try:
        replay = await handle_outcomes(orbital, {**base, "evaluation_id": "e_" + "b" * 64, "spec_digest": served})
    except EngineError:
        return  # refused: the replay could not change the evaluation the outcome cites
    stored = await graph_driver.execute_query(
        cypher="MATCH (o {outcome_id: 'ob1-outcome'}) RETURN o.evaluation_id AS evaluation_id",
        parameters={},
        database=orbital,
    )
    raise AssertionError(
        f"OB1: a keyed replay citing another evaluation was accepted ({replay}); the node still cites "
        f"{[row['evaluation_id'] for row in stored]}"
    )


# ── SCE-W6 (PR #681): harness surface vs the D-5 effect classes ───────────────────────────────
#
# The auditor re-ran the catalog checks independently. All 56 asserted laws match their CEG source
# on raw bytes and at their YAML pointer. The compiler's _verify_law (SCE e0f9e67) accepts all 56,
# and harness_surface_violations reports 0. These two checks cover what still does not hold.
#
# W6-1. D-5 gives three subject actions a write effect class: sync (graph upsert), outcomes (outcome
#   node and RESULTED_IN edge) and resolve (RESOLVED_FROM edge). The harness surface declares no
#   observation of any of those effects. It records no typed Unknown for them either. A fixture
#   case (W7) for a write action has nothing to observe its declared effect through, and nothing
#   says so. The State specimen observes its write effect (OperationReceiptCount).
# W6-2. U-W6-1 says the packet-pair observation is not declared because the packet store has no
#   port (D-6). l9.harness-surface/v1 requires target_port_ref only of a fault_injection control.
#   An observation takes none (GateRegistration here declares none), so that reason does not hold.

_W6_SURFACE = Path(__file__).resolve().parents[2] / "contracts/CEG_HARNESS_SURFACE.yaml"
_W6_WRITE_ACTIONS = ("sync", "outcomes", "resolve")  # SCE-W1 D-5: effect class "write"


def _w6_typed_unknowns(text: str) -> dict[str, str]:
    """The surface's typed-Unknown entries (`# - <id>: ...`, continued on indented comment lines)."""
    entries: dict[str, str] = {}
    current: str | None = None
    for line in text.splitlines():
        if not line.startswith("#"):
            current = None
            continue
        body = line[1:]
        head = re.match(r"\s*-\s*([\w-]+):\s*(.*)", body)
        if head:
            current = head.group(1)
            entries[current] = head.group(2)
        elif current and body.startswith("   "):
            entries[current] += " " + body.strip()
        else:
            current = None
    return entries


@pytest.mark.unit
def test_w6_1_every_d5_write_effect_is_observable_or_a_typed_unknown() -> None:
    import yaml

    text = _W6_SURFACE.read_text(encoding="utf-8")
    observations = yaml.safe_load(text)["harness_observations"]
    observed = " ".join(f"{o['observation_ref']} {o['result_contract_ref']}" for o in observations).lower()
    unknowns = " ".join(_w6_typed_unknowns(text).values()).lower()
    uncovered = [
        action
        for action in _W6_WRITE_ACTIONS
        if not re.search(rf"\b{action}\b", observed) and not re.search(rf"\b{action}\b", unknowns)
    ]
    assert uncovered == [], (
        "W6-1: the harness surface neither observes nor records as a typed Unknown the D-5 write "
        f"effect of {uncovered}; a W7 fixture case for these actions has no declared way to observe it"
    )


@pytest.mark.unit
def test_w6_2_no_observation_is_withheld_for_want_of_a_port() -> None:
    unknowns = _w6_typed_unknowns(_W6_SURFACE.read_text(encoding="utf-8"))
    withheld = {
        uid: entry
        for uid, entry in unknowns.items()
        if re.search(r"\bobservation\b", entry, re.I) and re.search(r"\bport\b", entry, re.I)
    }
    assert withheld == {}, (
        "W6-2: an observation is withheld because a store has no port, but l9.harness-surface/v1 "
        f"requires target_port_ref only of a fault_injection control: {withheld}"
    )
