"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-interventions, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-ITV: what the design pack ``l9-interventions`` declares, what became of
each part of ``l9-org-r``, and the synthetic statements that ``tests/integration/test_l9_interventions.py`` loads. Every
name in them is invented.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

import pytest
import yaml

from engine.config.loader import admission_defects
from engine.config.schema import DomainSpec
from engine.scoring.assembler import ScoringAssembler
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tools.lower_topology_packets import canonical, sha256

pytestmark = pytest.mark.unit

REPO = DESIGN_PACKS_ROOT.parents[2]
TENANT = "l9-interventions"
PACK = DESIGN_PACKS_ROOT / TENANT / "spec.yaml"
RAW: dict[str, Any] = yaml.safe_load(PACK.read_text(encoding="utf-8"))
OLD: dict[str, Any] = yaml.safe_load((DESIGN_PACKS_ROOT / "l9-org-r" / "spec.yaml").read_text(encoding="utf-8"))
LANE = REPO / "docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/lanes/DIX-ITV.md"
FROZEN = {
    "l9-org": "cf83c837fe2171b37f8f1b6712f60f9736f422e4f1e0e7e2d77b37eb48e4e482",
    "l9-org-r": "ac03b89b06d658f051c4caa22bf8fab45e7143f550d0e956b81f22f28323664b",
}

# --- synthetic statements ---------------------------------------------------------------------------------------------

OBJECTIVE = "objective:synthetic-1"
DAY_1, DAY_2, DAY_3 = (f"2026-12-0{day}T08:00:00Z" for day in (1, 2, 3))
Rows = list[tuple[str, dict[str, Any]]]  # (entity type, row)
ORDER = [endpoint["path"].removeprefix("/v1/sync/") for endpoint in RAW["sync"]["endpoints"]]


def _edge(kind: str, start: str, end: str, record: str) -> tuple[str, dict[str, Any]]:
    row = {"from_id": start, "to_id": end, "evidence_ref": f"{record}/{kind}/{start}/{end}", "source_ref": record}
    return kind, {**row, "confidence": 0.9, "assertion_status": "reported", "polarity": "positive"}


def stated(subject: str, name: str, state: str, at: str) -> Rows:
    """``subject`` is ``finding`` (open, closed) or ``decision`` (decided, undecided)."""
    record = f"synthetic:{subject}-{name}-{state}-{at}"
    return [
        ("statement-records", {"record_id": record, "stated_at": at}),
        (f"intervention-{subject}s", {f"{subject}_id": name}),
        _edge(f"{subject}-stated-{state}", name, record, record),
    ]


def blocks(name: str, capability: str) -> Rows:
    nodes: Rows = [("intervention-findings", {"finding_id": name}), _capability(capability)]
    return [*nodes, _edge("finding-blocks-capability", name, capability, "synthetic:blocks")]


def needs(capability: str, upstream: str) -> Rows:
    edge = _edge("capability-needs-capability", capability, upstream, "synthetic:needs")
    return [_capability(capability), _capability(upstream), edge]


def _capability(name: str) -> tuple[str, dict[str, Any]]:
    return "intervention-capabilities", {"capability_id": name}


def intervention(
    name: str,
    at: str,
    *,
    decisions: tuple[str, ...] = (),
    findings: tuple[str, ...] = (),
    capabilities: tuple[str, ...] = (),
    reach_stated: bool = True,
    kind: str = "change",
    **values: float,
) -> Rows:
    """One dated proposal. Its id covers its content, so another content is another node."""
    linked = {"decision": decisions, "finding": findings, "capability": capabilities}
    digest = sha256(canonical([name, at, linked, reach_stated, kind, values])).removeprefix("sha256:")[:12]
    statement, record = f"{name}@{at}#{digest}", f"synthetic:{name}-{at}-{digest}"
    row = {"statement_id": statement, "intervention_id": name, "intervention_kind": kind, "stated_at": at}
    row |= {"record_evidence_ref": record, "decisions_needed": len(decisions), **values}
    if reach_stated:
        row["reach_links"] = len(findings) + len(capabilities)
    return [
        ("interventions", {"intervention_id": name}),
        ("intervention-objectives", {"objective_id": OBJECTIVE}),
        *(("intervention-decisions", {"decision_id": item}) for item in decisions),
        *(("intervention-findings", {"finding_id": item}) for item in findings),
        *(_capability(item) for item in capabilities),
        ("intervention-statements", row),
        *(_edge("intervention-needs-decision", statement, item, record) for item in decisions),
        *(_edge("intervention-addresses-finding", statement, item, record) for item in findings),
        *(_edge("intervention-proposes-capability", statement, item, record) for item in capabilities),
        _edge("intervention-serves-objective", statement, OBJECTIVE, record),
        _edge("intervention-statement-of", statement, name, record),
    ]


def batches(rows: Rows) -> list[dict[str, Any]]:
    """The rows as ``sync`` payloads in the pack's order, which links a statement to its intervention last."""
    held: dict[str, dict[bytes, dict[str, Any]]] = {}
    for kind, row in rows:
        held.setdefault(kind, {})[canonical(row)] = row
    assert not set(held) - set(ORDER), sorted(set(held) - set(ORDER))
    return [{"entity_type": kind, "batch": list(held[kind].values())} for kind in ORDER if kind in held]


# --- tests ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("pack", sorted(FROZEN))
def test_the_older_packs_keep_their_bytes(pack: str) -> None:
    content = (DESIGN_PACKS_ROOT / pack / "spec.yaml").read_bytes()
    assert hashlib.sha256(content).hexdigest() == FROZEN[pack]


def test_the_pack_is_admitted_and_only_proposed() -> None:
    spec = DomainSpec.model_validate(RAW)
    assert admission_defects(spec) == []
    for direction in spec.queryschema.matchdirections:
        assert ScoringAssembler(spec).assemble_scoring_clause(direction, {})
    assert spec.domain.id == TENANT
    assert spec.domain.version.endswith("-proposed")


def _parts_of_the_old_pack() -> set[str]:
    nodes, edges = OLD["ontology"]["nodes"], OLD["ontology"]["edges"]
    parts = {f"node {node['label']}" for node in nodes}
    parts |= {f"property {node['label']}.{prop['name']}" for node in nodes for prop in node["properties"]}
    parts |= {f"edge {edge['type']}" for edge in edges} | {f"gate {gate['name']}" for gate in OLD["gates"]}
    parts |= {f"dimension {dim['name']}" for dim in OLD["scoring"]["dimensions"]}
    return parts | {f"direction {name}" for name in OLD["queryschema"]["matchdirections"]}


def _table() -> list[list[str]]:
    """The rows of the lane document's table of the old pack: parts, word, reason."""
    section = LANE.read_text(encoding="utf-8").split("| Part | Became | Reason |\n|---|---|---|\n")[1].split("\n\n")[0]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in section.splitlines()]


def test_the_lane_document_accounts_for_every_part_of_the_old_pack() -> None:
    parts = [part for cell, _, _ in _table() for part in re.findall(r"`([^`]+)`", cell)]
    assert len(parts) == len(set(parts)), "a part is listed twice"
    assert set(parts) == _parts_of_the_old_pack()
    assert {word for _, word, _ in _table()} == {"harvested", "changed", "left out"}
    assert all(reason.strip() for _, _, reason in _table())


def test_what_is_called_left_out_is_not_in_the_pack() -> None:
    cells = " ".join(cell for cell, word, _ in _table() if word == "left out")
    out = set(re.findall(r"`(?:node|edge) (\w+)`", cells))
    kept = {node["label"] for node in RAW["ontology"]["nodes"]} | {edge["type"] for edge in RAW["ontology"]["edges"]}
    assert "Repository" in out
    assert not out & kept


def test_nothing_in_the_pack_learns() -> None:
    for block in ("feedbackloop", "causal", "counterfactual"):
        assert RAW[block] == {"enabled": False}
    text = " ".join(str(value).lower() for value in (RAW["ontology"], RAW["scoring"], RAW["sync"]))
    assert not re.search(r"outcome|learn|feedback", text)


def test_no_name_or_text_of_the_pack_advises_or_states_a_cause() -> None:
    served = {key: value for key, value in RAW.items() if key not in ("causal", "counterfactual")}
    text = re.sub(r"[_\-]", " ", str(served).lower())
    assert not re.search(r"\b(recommend\w*|best|optimal|should|caus\w*|because|due to|led to|leads to)\b", text)


def test_every_score_names_its_evidence_and_only_the_admitting_ones_weigh_nothing() -> None:
    dimensions = {dim["name"]: dim for dim in RAW["scoring"]["dimensions"]}
    admitting = {constraint["dimension"] for constraint in RAW["decision_arbitration"]["constraints"]}
    assert {name for name, dim in dimensions.items() if dim["defaultweight"] == 0.0} == admitting
    for name in set(dimensions) - admitting:
        assert "record_evidence_ref" in dimensions[name]["evidence_edges"]["properties"], name


def test_the_header_repeats_the_result_of_the_earlier_trial() -> None:
    header = " ".join(PACK.read_text(encoding="utf-8").split("\ndomain:")[0].replace("#", " ").split())
    assert all(text in header for text in ("found no demonstrated leverage", "That result stands", "is unproven"))


def test_nothing_outside_tests_and_records_names_the_pack() -> None:
    """Nothing registers, serves or advertises it."""
    roots = ("engine", "chassis", "config", "contracts", "scripts", "terraform", "tools", ".github", ".l9")
    files = [path for root in roots for path in (REPO / root).rglob("*") if path.is_file()]
    files += [path for path in REPO.iterdir() if path.is_file()]
    naming = [str(path.relative_to(REPO)) for path in files if TENANT.encode() in path.read_bytes()]
    assert naming == []
