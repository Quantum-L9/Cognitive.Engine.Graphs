"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, sync, two-writer, extensions]
owner: engine-team
status: active
--- /L9_META ---

L10 enriched extension capture (FROZEN two-writer addendum A2, D18-D22), without Neo4j.

Bounds (D21), confidence (A2 (b)), whole-row refusal reasons, omission and
null, the write shape the Cypher reads, the ack additions (A2 (c)), the
start-up refusal, pack admission of ``xenr_`` names, the proposal tool, and
the flag-off guarantee: the generated Cypher is byte-identical to main.
The Neo4j witnesses live in ``tests/integration/test_extension_capture.py``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from engine.config.settings import Settings, settings
from engine.sync.row_contract import (
    EXTENSION_MAX_KEYS,
    EXTENSION_MAX_VALUE_BYTES,
    ITEM_EXTENSIONS,
    REFUSAL_CONFIDENCE_INVALID,
    REFUSAL_EXTENSION_PROPERTY_REJECTED,
    SyncRowContract,
    WriterAdmission,
    classify_extensions,
    extensions_ack,
    sync_ack,
    writer_admission,
)

pytestmark = pytest.mark.unit

PACKS = Path(__file__).resolve().parents[1] / "fixtures" / "two_writer_packs"
OBSERVED_NODE = "odoo-plasticos-sync"
ENRICHED_NODE = "enrichment-engine"
# sha256 of the Cypher main (a39b1b6) generates: the twowriter endpoint under the
# two-writer contract, and every design pack's node sync endpoint with default flags.
MAIN_WRITER_SCOPED_SHA256 = "fdf2280249fa8037fb470e893870e209b3c676141938c65c3e185670bb1ae634"
# Retaken for plasticos 1.8.0 (ADR-114): its line writes four more edge properties; no other pack moved.
MAIN_DESIGN_PACKS_SHA256 = "e9fef378fed32f3fe2cdd58b4b2dbe58cc0070013df9953a5e69042a8e15fa7a"
# The served design packs MAIN_DESIGN_PACKS_SHA256 was taken over, and each pack admitted since,
# pinned on its own so the main digest keeps meaning "identical to main".
MAIN_DIGEST_PACKS = ("freight-matching", "mortgage-brokerage", "plasticos")
ADMITTED_SINCE_SHA256 = {
    # L9-DOMAIN-OPERATIONALIZATION-01 slice 1 (tests/fixtures/design_packs/l9-ops): Repository and
    # Capability node sync, and since 0.4.0 the Strategic Plan projection's StrategicPlanRevision and
    # StrategicNode (STRATEGIC-PLANNER-ACTIVATION-01); the first two endpoints' Cypher did not move. 0.8.0 adds
    # RepositoryReference; without that endpoint the digest is 0.7.0's, fe897ff2.
    "l9-ops": "d1ad90dc29b688d2e8284ef90ed0db9a6fafcfe0a736a362f9f9c87eefedd582",
    # CEG-DOMAIN-NEUTRAL-DOGFOOD S1 (tests/fixtures/design_packs/l9-org).
    "l9-org": "910b8764628b486adcfea4e4caaa36aab9ba2f0679bf1bb6e0bfbe0a5ea3a348",
    # CEG-DOMAIN-NEUTRAL-DOGFOOD S2R / S4R-PREREG R2 + R3 (tests/fixtures/design_packs/l9-org-r): the
    # l9-org revision whose Intervention also carries reach_modelled / reach_modelled_ref, and whose
    # interventions endpoint no longer writes the ADVANCES taxonomy edge (synced as evidence instead).
    "l9-org-r": "f181386b48e692f6ee8b68a343be57924c4cf4866b2e5bcedc7fda9cacfcaf5a",
    # L9-DOMAIN-INTELLIGENCE-EXPANSION-01 lane DIX-ITV (tests/fixtures/design_packs/l9-interventions): the
    # seven node endpoints of 0.1.0-proposed. Its eleven relationship endpoints are not in this digest, as in
    # every pack: another function writes their Cypher.
    "l9-interventions": "1c6b42b7cf8ac835cade988a9c006a07b0f9d121c9ea892c9147cc49a851cf2b",
}


@pytest.fixture
def two_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_provenance_precedence_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_scoped_line_delete_enabled", True)
    monkeypatch.setattr(settings, "sync_writer_node_provenance", {OBSERVED_NODE: "observed", ENRICHED_NODE: "enriched"})


@pytest.fixture
def capture(two_writer: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_enriched_extension_capture_enabled", True)


@pytest.fixture
def spec(two_writer: None) -> Any:
    from engine.config.loader import DomainPackLoader

    return DomainPackLoader(config_path=str(PACKS)).load_domain("twowriter")


def endpoint(spec: Any) -> Any:
    return spec.sync.endpoints[0]


def contract(spec: Any) -> SyncRowContract:
    return SyncRowContract.from_spec(spec, endpoint(spec))


def eie(site: str = "s1", version: int = 1, lines: list[dict[str, Any]] | None = None, **values: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"site_id": site, "sync_version": version, "line_provenance": "enriched", **values}
    if lines is not None:
        row["lines"] = lines
    return row


def odoo(
    site: str = "s1", version: int = 1, lines: list[dict[str, Any]] | None = None, **values: Any
) -> dict[str, Any]:
    row: dict[str, Any] = {"site_id": site, "sync_version": version, "line_provenance": "observed", **values}
    if lines is not None:
        row["lines"] = lines
    return row


def line(line_id: str, provenance: str, **values: Any) -> dict[str, Any]:
    return {"code": "K1", "line_id": line_id, "provenance": provenance, **values}


def admit(spec: Any, *rows: Any, node: str = ENRICHED_NODE) -> WriterAdmission:
    from engine.sync.writer_context import writer_node

    with writer_node(node):
        return writer_admission(spec, endpoint(spec), list(rows))


def reasons(admission: WriterAdmission) -> list[str]:
    return [refusal.reason for refusal in admission.refusals]


# ── D21 bounds ────────────────────────────────────────────────────────────────

DECLARED = frozenset({"site_id", "title"})
TARGETS = frozenset({"title"})


@pytest.mark.parametrize(
    "value",
    ["text", "", 0, -(2**63), 2**63 - 1, 1.5, True, [], ["a", "b"], [1, 2], [0.5], [True, False], "é" * 2048],
)
def test_a_bounded_scalar_or_homogeneous_scalar_list_is_captured(value: Any) -> None:
    found = classify_extensions({"site_id": "s", "extra": value}, DECLARED, TARGETS)
    assert found.refusal is None
    assert found.captured == {"extra": value}


@pytest.mark.parametrize(
    "value",
    [
        {"nested": 1},
        [{"nested": 1}],
        [1, "a"],
        [1, 1.5],
        [None],
        [["a"]],
        float("nan"),
        float("inf"),
        2**63,
        "x" * (EXTENSION_MAX_VALUE_BYTES + 1),
        "é" * (EXTENSION_MAX_VALUE_BYTES // 2 + 1),
        ["abcdefgh"] * 500,
    ],
)
def test_an_out_of_bounds_value_refuses_the_map(value: Any) -> None:
    found = classify_extensions({"site_id": "s", "extra": value}, DECLARED, TARGETS)
    assert found.refusal == REFUSAL_EXTENSION_PROPERTY_REJECTED


@pytest.mark.parametrize("name", ["Extra", "1extra", "_extra", "extra-key", "x" * 65, "xenr_extra", "extra key"])
def test_a_bad_name_refuses_the_map(name: str) -> None:
    assert classify_extensions({name: "v"}, DECLARED, TARGETS).refusal == REFUSAL_EXTENSION_PROPERTY_REJECTED


def test_names_at_the_bounds_are_captured() -> None:
    found = classify_extensions({"a": 1, "a" + "_" * 63: 2}, DECLARED, TARGETS)
    assert found.refusal is None
    assert set(found.captured) == {"a", "a" + "_" * 63}


def test_more_than_32_extension_keys_refuse_the_map() -> None:
    at_limit = {f"k{index}": index for index in range(EXTENSION_MAX_KEYS)}
    assert classify_extensions(at_limit, DECLARED, TARGETS).refusal is None
    over = {**at_limit, "one_more": 1}
    assert classify_extensions(over, DECLARED, TARGETS).refusal == REFUSAL_EXTENSION_PROPERTY_REJECTED


def test_declared_keys_and_provenance_companions_are_never_captured() -> None:
    found = classify_extensions(
        {"site_id": "s", "title": "T", "title_provenance": "enriched", "other_provenance": "enriched"},
        DECLARED,
        TARGETS,
    )
    assert found.captured == {}
    assert "other_provenance" not in found.handled  # dropped and counted, as before


def test_a_null_extension_value_is_ignored_never_a_clear() -> None:
    found = classify_extensions({"extra": None}, DECLARED, TARGETS)
    assert (found.refusal, found.captured, "extra" in found.handled) == (None, {}, True)


# ── A2 (b) confidence ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("confidence", [0, 0.0, 0.5, 1, 1.0])
def test_a_valid_confidence_travels_with_its_value(confidence: float) -> None:
    found = classify_extensions(
        {"title": "T", "title_confidence": confidence, "extra": "v", "extra_confidence": confidence},
        DECLARED,
        TARGETS,
    )
    assert found.refusal is None
    assert found.declared_confidence == {"title": confidence}
    assert found.captured_confidence == {"extra": confidence}


@pytest.mark.parametrize(
    "confidence", [1.01, -0.01, float("nan"), float("inf"), 10**400, -(10**400), True, "0.5", [0.5]]
)
def test_an_invalid_confidence_refuses_the_map(confidence: Any) -> None:
    for values in ({"title": "T", "title_confidence": confidence}, {"extra": "v", "extra_confidence": confidence}):
        assert classify_extensions(values, DECLARED, TARGETS).refusal == REFUSAL_CONFIDENCE_INVALID


def test_a_value_without_confidence_carries_none_so_a_stored_one_is_removed() -> None:
    found = classify_extensions({"title": "T", "extra": "v"}, DECLARED, TARGETS)
    assert (found.declared_confidence, found.captured_confidence) == ({"title": None}, {"extra": None})


def test_a_confidence_of_no_written_value_is_dropped() -> None:
    found = classify_extensions({"title_confidence": 0.5, "ghost_confidence": 0.5}, DECLARED, TARGETS)
    assert (found.declared_confidence, found.captured_confidence) == ({}, {})
    assert not {"title_confidence", "ghost_confidence"} & found.handled


def test_bounds_win_over_confidence_when_both_fail() -> None:
    found = classify_extensions({"Bad": 1, "title": "T", "title_confidence": 2.0}, DECLARED, TARGETS)
    assert found.refusal == REFUSAL_EXTENSION_PROPERTY_REJECTED


# ── admission ─────────────────────────────────────────────────────────────────


def test_an_enriched_row_out_of_bounds_is_refused_whole(spec: Any, capture: None) -> None:
    admission = admit(spec, eie("ok", extra="v"), {**eie("bad"), "Bad": 1}, eie("conf", title="T", title_confidence=9))
    assert [row["site_id"] for row in admission.admitted] == ["ok"]
    assert reasons(admission) == [REFUSAL_EXTENSION_PROPERTY_REJECTED, REFUSAL_CONFIDENCE_INVALID]


def test_a_line_item_out_of_bounds_refuses_its_row(spec: Any, capture: None) -> None:
    admission = admit(spec, eie("s", lines=[line("1", "enriched", grade={"nested": True})]))
    assert reasons(admission) == [REFUSAL_EXTENSION_PROPERTY_REJECTED]


def test_an_observed_row_is_never_refused_for_extensions(spec: Any, capture: None) -> None:
    admission = admit(spec, {**odoo("s", title_confidence=7), "Bad": {"x": 1}}, node=OBSERVED_NODE)
    assert (len(admission.admitted), admission.refusals) == (1, [])


def test_without_capture_an_undeclared_key_is_not_a_refusal(spec: Any, two_writer: None) -> None:
    admission = admit(spec, {**eie("s"), "Bad": {"x": 1}})
    assert (len(admission.admitted), admission.refusals) == (1, [])


# ── the write shape ───────────────────────────────────────────────────────────


def test_an_enriched_row_projects_its_captures_and_confidences(spec: Any, capture: None) -> None:
    rows, dropped = contract(spec).project(
        [
            eie(
                "s",
                title="T",
                title_provenance="enriched",
                title_confidence=0.7,
                grade="A",
                grade_confidence=0.4,
                score=3,
                other_provenance="x",
                lines=[line("1", "enriched", direction="in", direction_confidence=0.9, colour="red")],
            )
        ]
    )
    row = rows[0]
    assert row["ext"] == {
        "xenr_grade": "A",
        "xenr_grade_provenance": "enriched",
        "xenr_grade_confidence": 0.4,
        "xenr_score": 3,
        "xenr_score_provenance": "enriched",
        "xenr_score_confidence": None,
    }
    assert row["node"]["title_confidence"] == 0.7
    assert "grade" not in row["node"]
    item = row["children"]["lines"][0]
    assert item[ITEM_EXTENSIONS] == {
        "rel": {"xenr_colour": "red", "xenr_colour_provenance": "enriched", "xenr_colour_confidence": None},
        "conf": {"direction_confidence": 0.9},
        "node": {},
    }
    assert "colour" not in item
    assert dropped == {"other_provenance": 1}


def test_an_observed_row_captures_nothing_and_clears_confidences(spec: Any, capture: None) -> None:
    rows, dropped = contract(spec).project(
        [
            odoo(
                "s",
                title="T",
                title_provenance="observed",
                title_confidence=0.5,
                grade="A",
                lines=[line("1", "observed", direction="in", colour="red")],
            )
        ]
    )
    row = rows[0]
    assert row["ext"] == {}
    assert row["node"]["title_confidence"] is None  # an observed value replaces X: X_confidence goes with it
    assert row["children"]["lines"][0][ITEM_EXTENSIONS] == {
        "rel": {},
        "conf": {"direction_confidence": None},
        "node": {},
    }
    assert dropped == {"grade": 1, "lines[].colour": 1, "title_confidence": 1}


def test_omitted_extension_keys_write_nothing(spec: Any, capture: None) -> None:
    rows, _ = contract(spec).project([eie("s", title=None)])
    assert rows[0]["ext"] == {}
    assert "title_confidence" not in rows[0]["node"]  # no value written: no confidence moves


def test_captured_keys_are_not_undeclared_defects_even_when_refused(spec: Any, capture: None) -> None:
    rows = [eie("s", grade="A", lines=[line("1", "enriched", colour="red")]), odoo("o", grade="A")]
    assert contract(spec).defects(rows, refuse_undeclared=True) == [
        "row 1 grade: expected no such declared property, got string"
    ]


# ── A2 (c) ack ────────────────────────────────────────────────────────────────


def test_the_ack_counts_captured_keys_of_written_rows_only(spec: Any, capture: None) -> None:
    admission = admit(
        spec,
        eie("a", grade="A", lines=[line("1", "enriched", colour="red"), line("2", "enriched", colour="blue")]),
        eie("b", grade="B", size=3),
        {**eie("c"), "Bad": 1},
        eie("d", title="T", title_confidence=-1),
    )
    write_rows = [
        {"row_index": 0, "id": "a", "stale_write": False},
        {"row_index": 1, "id": "b", "stale_write": True, "stored_version": 9, "incoming_version": 1},
    ]
    ack = extensions_ack(admission, write_rows)
    assert ack == {
        "ack_extensions": "l9.ceg.sync-ack/v1.1",
        "extensions": {"captured": {"grade": 1, "lines[].colour": 2}, "rejected_rows": 2},
    }
    v1, stale = sync_ack(admission.refusals, write_rows)
    assert v1["ack_schema"] == "l9.ceg.sync-ack/v1"  # A2 (c): unchanged
    assert [row["reason"] for row in v1["rows"]] == [
        REFUSAL_EXTENSION_PROPERTY_REJECTED,
        REFUSAL_CONFIDENCE_INVALID,
        "stale_sync_version",
    ]
    assert stale == 1


def test_the_ack_counts_only_rows_that_reached_the_write(spec: Any, capture: None) -> None:
    """A row causal validation drops before the write captures nothing; ``row_index`` indexes the written batch."""
    admission = admit(spec, eie("a", grade="A"), eie("b", size=3), eie("c", grade="C"))
    written = [admission.admitted[1], admission.admitted[2]]  # "a" removed before the write
    write_rows = [
        {"row_index": 0, "id": "b", "stale_write": True, "stored_version": 9, "incoming_version": 1},
        {"row_index": 1, "id": "c", "stale_write": False},
    ]
    ack = extensions_ack(admission, write_rows, written)
    assert ack["extensions"] == {"captured": {"grade": 1}, "rejected_rows": 0}


def test_no_extension_ack_without_capture(spec: Any, two_writer: None) -> None:
    assert extensions_ack(admit(spec, eie("a", grade="A")), []) == {}


# ── start-up, admission, flag off ─────────────────────────────────────────────


def test_capture_refuses_to_start_without_the_two_writer_contract() -> None:
    with pytest.raises(ValueError, match="requires sync_writer_scoped_line_delete_enabled"):
        Settings(sync_enriched_extension_capture_enabled=True, sync_writer_scoped_line_delete_enabled=False)


def _pack_with(spec: Any, mutate: Any) -> Any:
    data = spec.model_dump(mode="json", exclude_unset=True)
    mutate(data)
    return type(spec).model_validate(data)


def test_admission_refuses_xenr_declarations_and_readers_with_capture_on(spec: Any, capture: None) -> None:
    from engine.config.loader import admission_defects

    assert admission_defects(spec) == []
    declared = _pack_with(
        spec, lambda data: data["ontology"]["nodes"][0]["properties"].append({"name": "xenr_grade", "type": "string"})
    )
    assert any("'xenr_grade'" in defect for defect in admission_defects(declared))
    read = _pack_with(spec, lambda data: data["scoring"]["dimensions"][0].update(candidateprop="xenr_capacity"))
    assert any("reads an 'xenr_' property" in defect for defect in admission_defects(read))


@pytest.mark.parametrize("unvalidated", [False, True])
def test_an_xenr_pack_is_withheld_as_an_extension_defect_whatever_the_override(
    spec: Any, capture: None, monkeypatch: pytest.MonkeyPatch, unvalidated: bool
) -> None:
    from engine.config.loader import withholding_reason

    monkeypatch.setattr(settings, "unvalidated_domain_packs_enabled", unvalidated)
    monkeypatch.setattr(settings, "scoring_admission_check_enabled", False)
    monkeypatch.setattr(settings, "admission_checks_full_match", False)
    assert withholding_reason(spec) is None
    declared = _pack_with(
        spec, lambda data: data["ontology"]["nodes"][0]["properties"].append({"name": "xenr_grade", "type": "string"})
    )
    reason = withholding_reason(declared)
    assert reason is not None
    assert "captured-extension defect" in reason
    assert "'xenr_grade'" in reason
    assert "do not compile" not in reason
    assert "does not serve" in reason


def test_derived_keys_of_a_maximum_length_name_compile() -> None:
    """The 64-character bound is on the base name; its xenr_/companion keys are longer and still valid."""
    from engine.sync import generator as gen
    from engine.sync.row_contract import confidence_companion, extension_key, provenance_companion

    name = "a" * 64
    assert gen._key(name, store="captured", part="confidence") == confidence_companion(extension_key(name))
    assert gen._key(name, store="captured", part="provenance") == provenance_companion(extension_key(name))
    assert gen._key(name, part="provenance") == provenance_companion(name)
    clauses = "\n".join(gen._promotion_clauses("n", frozenset({name}), frozenset({name})))
    assert f"n.xenr_{name}_confidence" in clauses
    assert f"n.{name}_provenance" in clauses
    entries = gen._confidence_entries("node_row", "n", frozenset({name}))
    assert gen._projection("node_row", entries).startswith(f"node_row{{.*, {name}_confidence: ")
    with pytest.raises(ValueError, match="maximum length"):
        gen._key("a" * 65, part="confidence")
    with pytest.raises(ValueError, match="Invalid label or type"):
        gen._projection("node_row", [("n} DETACH DELETE n //", "1")])
    with pytest.raises(ValueError, match="Invalid property key"):
        gen._projection("node_row", [("a" * 65 + "_confidence", "1")])  # no valid base name


def test_admission_refuses_extension_reads_not_extension_names(spec: Any, capture: None) -> None:
    from engine.config.loader import admission_defects

    def gate(update: dict[str, Any]) -> Any:
        return _pack_with(spec, lambda data: data["gates"][0].update(update))

    # A name or description is not a property read.
    assert admission_defects(gate({"name": "xenr_audit"})) == []
    assert admission_defects(gate({"description": "replaces xenr_grade once declared"})) == []
    # A literal operand is bound as a parameter, never read as a property.
    literal = {"edgepredicates": [{"property": "direction", "equals": "v1.xenr_grade"}]}
    assert not any("reads an" in d for d in admission_defects(gate(literal)))
    # A property-naming field or a Cypher property access is.
    assert any("reads an 'xenr_' property" in d for d in admission_defects(gate({"candidateprop": "xenr_grade"})))
    traversal = _pack_with(
        spec,
        lambda data: data.__setitem__(
            "traversal", {"steps": [{"name": "s", "pattern": "(candidate)-[:R]->(m {k: m.xenr_grade})"}]}
        ),
    )
    assert any("traversal: reads" in d for d in admission_defects(traversal))
    for pattern in ("(candidate)-[:R]->(m {xenr_grade: 'A'})", "(candidate)-[:R]->(m {k: 1, `xenr_grade`: 'A'})"):
        mapped = _pack_with(
            spec,
            lambda data, pattern=pattern: data.__setitem__("traversal", {"steps": [{"name": "s", "pattern": pattern}]}),
        )
        assert any("traversal: reads" in d for d in admission_defects(mapped)), pattern


def test_the_extension_read_pattern_names_the_capture_prefix() -> None:
    from engine.config.loader import _EXTENSION_READ
    from engine.sync.row_contract import EXTENSION_PREFIX

    assert EXTENSION_PREFIX in _EXTENSION_READ.pattern


@pytest.mark.parametrize(
    "fragment",
    [
        "n.xenr_g",
        "n.`xenr_g`",
        "n['xenr_g']",
        'properties(n)["xenr_g"]',
        "n[ 'xenr_g' ]",
        "{xenr_g: 1}",
        "{a: 1, `xenr_g`: 2}",
    ],
)
def test_every_cypher_property_access_form_is_an_extension_read(fragment: str) -> None:
    from engine.config.loader import _EXTENSION_READ

    assert _EXTENSION_READ.search(fragment) is not None


@pytest.mark.parametrize("fragment", ["n.grade", "n['grade']", "'xenr_g'", "xenr_audit", "{grade: 'xenr_g'}"])
def test_a_non_read_mention_is_not_an_extension_read(fragment: str) -> None:
    from engine.config.loader import _EXTENSION_READ

    assert _EXTENSION_READ.search(fragment) is None


def test_a_maximum_length_governed_name_compiles_on_match_set(spec: Any) -> None:
    """UNWINDMATCHSET with ``fieldsupdated``: a 64-character governed name's ``_provenance`` key (75) is valid."""
    from engine.sync.generator import SyncGenerator

    name = "g" * 64

    def add_depot(data: dict[str, Any]) -> None:
        data["ontology"]["nodes"].append(
            {
                "label": "Depot",
                "managedby": "sync",
                "properties": [
                    {"name": "depot_id", "type": "string", "required": True},
                    {"name": name, "type": "string"},
                    {"name": f"{name}_provenance", "type": "enum", "values": ["observed", "enriched"]},
                ],
            }
        )
        data["sync"]["endpoints"].append(
            {
                "path": "/v1/sync/depots",
                "targetnode": "Depot",
                "idproperty": "depot_id",
                "batchstrategy": "UNWINDMATCHSET",
                "fieldsupdated": [name],
            }
        )

    pack = _pack_with(spec, add_depot)
    cypher = SyncGenerator(pack).generate_sync_query(pack.sync.endpoints[-1], [{"depot_id": "d1", name: "x"}])
    assert f"n.{name}_provenance = CASE WHEN" in cypher


def test_admission_is_unchanged_with_capture_off(spec: Any, two_writer: None) -> None:
    from engine.config.loader import admission_defects

    declared = _pack_with(
        spec, lambda data: data["ontology"]["nodes"][0]["properties"].append({"name": "xenr_grade", "type": "string"})
    )
    assert not any("xenr_" in defect for defect in admission_defects(declared))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_flag_off_cypher_is_byte_identical_to_main(spec: Any, two_writer: None) -> None:
    from engine.sync.generator import SyncGenerator

    assert _sha(SyncGenerator(spec).generate_sync_query(endpoint(spec), [])) == MAIN_WRITER_SCOPED_SHA256


def test_flag_off_design_pack_cypher_is_byte_identical_to_main() -> None:
    from engine.config.loader import DomainPackLoader
    from engine.sync.generator import SyncGenerator
    from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

    digest = hashlib.sha256()
    added: dict[str, Any] = {}
    loader = DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT))
    for name in sorted(path.name for path in Path(DESIGN_PACKS_ROOT).iterdir() if path.is_dir()):
        try:
            pack = loader.load_domain(name)
        except Exception:  # a withheld pack generates nothing, on main as here
            continue
        pack_digest = digest if name in MAIN_DIGEST_PACKS else added.setdefault(name, hashlib.sha256())
        for sync_endpoint in pack.sync.endpoints if pack.sync else []:
            if sync_endpoint.targetedge:
                continue
            try:
                cypher = SyncGenerator(pack).generate_sync_query(sync_endpoint, [])
            except Exception as exc:  # recorded the same way as on main
                cypher = f"ERR {type(exc).__name__}"
            pack_digest.update(f"{name}{sync_endpoint.path}\n{cypher}\n".encode())
    assert digest.hexdigest() == MAIN_DESIGN_PACKS_SHA256
    assert {name: d.hexdigest() for name, d in added.items()} == ADMITTED_SINCE_SHA256


def test_flag_off_projection_adds_nothing(spec: Any, two_writer: None) -> None:
    rows, dropped = contract(spec).project([eie("s", grade="A", lines=[line("1", "enriched", colour="red")])])
    assert "ext" not in rows[0]
    assert ITEM_EXTENSIONS not in rows[0]["children"]["lines"][0]
    assert dropped == {"grade": 1, "lines[].colour": 1}


def test_capture_on_cypher_writes_extensions_and_promotes(spec: Any, capture: None) -> None:
    from engine.sync.generator import SyncGenerator

    cypher = SyncGenerator(spec).generate_sync_query(endpoint(spec), [])
    assert "SET n += row.ext" in cypher
    assert "SET rel += child_row._l9_ext.rel" in cypher
    assert "_l9_ext: null" in cypher  # never stored on the child node
    assert "REMOVE n.xenr_title, n.xenr_title_provenance, n.xenr_title_confidence" in cypher
    assert cypher.startswith("UNWIND")
    assert "RETURN row_index, " in cypher


def test_promotion_off_keeps_capture(spec: Any, capture: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.sync.generator import SyncGenerator

    monkeypatch.setattr(settings, "sync_extension_promotion_enabled", False)
    cypher = SyncGenerator(spec).generate_sync_query(endpoint(spec), [])
    assert "SET n += row.ext" in cypher
    assert "promote" not in cypher


# ── the proposal tool ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "entry",
    [
        {"kind": "node", "label": "Site", "key": "grade", "types": [{}]},
        {"kind": "node", "label": "Site", "key": "grade", "types": "string"},
        {"kind": "node", "label": "Site", "key": "grade", "count": [1]},
        {"kind": "node", "label": "Site", "key": "grade", "count": "3"},
        {"kind": "node", "label": "Site", "key": "grade", "count": True},
        {"kind": "node", "label": None, "key": "grade"},
        {"kind": "line", "label": "Site", "edge": "HANDLES", "key": "colour"},
        {"kind": [], "label": "Site", "key": "grade"},
    ],
)
def test_a_malformed_report_entry_is_refused_not_a_traceback(tmp_path: Path, entry: dict[str, Any]) -> None:
    from tools.propose_pack_extension import ReportError, main, propose

    with pytest.raises(ReportError):
        propose({"captures": [entry]})
    (tmp_path / "report.json").write_text(json.dumps({"captures": [entry]}))
    assert main(["--report", "report.json", "--root", str(tmp_path)]) == 2


def test_the_proposal_declares_undeclared_keys_and_lists_pending_promotions(tmp_path: Path) -> None:
    import yaml

    from tools.propose_pack_extension import main, propose

    report = {
        "captures": [
            {"kind": "node", "label": "Site", "key": "grade", "count": 3, "types": ["string"], "declared": False},
            {"kind": "node", "label": "Site", "key": "tags", "count": 1, "types": ["list<string>"], "declared": False},
            {
                "kind": "node",
                "label": "Site",
                "key": "mixed",
                "count": 2,
                "types": ["int", "string"],
                "declared": False,
            },
            {"kind": "node", "label": "Site", "key": "title", "count": 1, "types": ["string"], "declared": True},
            {
                "kind": "line",
                "label": "Site",
                "edge": "HANDLES",
                "field": "lines",
                "key": "colour",
                "count": 4,
                "types": ["string"],
                "declared": False,
            },
        ]
    }
    proposal = propose(report)
    assert proposal["nodes"]["Site"] == [
        {"name": "grade", "type": "string", "count": 3},
        {"name": "mixed", "type": "string", "count": 2},
        {"name": "tags", "type": "list", "items": {"type": "string"}, "count": 1},
    ]
    assert proposal["lines"]["Site.lines"]["properties"] == [{"name": "colour", "type": "string", "count": 4}]
    assert proposal["promotion_pending"] == ["Site.title: declared; the next sync of each carrier promotes it (D22)"]
    assert any("Site.mixed" in note for note in proposal["review"])
    assert "xenr_" not in json.dumps(proposal)
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    assert main(["--report", "report.json", "--root", str(tmp_path)]) == 0
    # The shared CLI path policy: a report outside --root is refused, never read.
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(report))
    (tmp_path / "root").mkdir()
    assert main(["--report", "../outside.json", "--root", str(tmp_path / "root")]) == 2
    assert main(["--report", str(outside), "--root", str(tmp_path / "root")]) == 2
    path.write_text(json.dumps({"captures": [{"kind": "node", "key": "Bad"}]}))
    assert main(["--report", "report.json", "--root", str(tmp_path)]) == 2
    assert yaml.safe_load(yaml.safe_dump(proposal)) == proposal


# ── #616 review round (companion collision, explicit null, readers, taxonomy, report bound) ──


def _with_node_props(spec: Any, *props: dict[str, Any]) -> Any:
    return _pack_with(spec, lambda data: data["ontology"]["nodes"][0]["properties"].extend(props))


def test_a_declared_property_named_like_a_companion_keeps_its_value(spec: Any, capture: None) -> None:
    pack = _with_node_props(spec, {"name": "rating", "type": "float"}, {"name": "rating_confidence", "type": "string"})
    found = SyncRowContract.from_spec(pack, endpoint(pack))
    assert "rating" not in found.confidence_targets
    rows, _ = found.project([eie("s", rating=1.0, rating_confidence="high")])
    assert rows[0]["node"]["rating_confidence"] == "high"


def test_an_explicit_null_clears_an_ungoverned_value_and_its_confidence(spec: Any, capture: None) -> None:
    pack = _with_node_props(spec, {"name": "quality", "type": "float"})
    found = SyncRowContract.from_spec(pack, endpoint(pack))
    cleared, _ = found.project([eie("s", quality=None)])
    assert "quality" in cleared[0]["node"]
    assert cleared[0]["node"]["quality_confidence"] is None
    omitted, _ = found.project([eie("s")])
    assert "quality_confidence" not in omitted[0]["node"]
    # A governed null never clears, so its confidence is left as stored.
    governed, _ = found.project([eie("s", title=None)])
    assert "title_confidence" not in governed[0]["node"]


def _with_dimension(spec: Any, update: dict[str, Any]) -> Any:
    return _pack_with(spec, lambda data: data["scoring"]["dimensions"][0].update(update))


def test_a_parameter_named_queryprop_is_not_an_extension_read(spec: Any, capture: None) -> None:
    from engine.config.loader import admission_defects

    priced = _with_dimension(spec, {"computation": "pricealignment", "queryprop": "xenr_target"})
    assert not any("reads an 'xenr_' property" in d for d in admission_defects(priced))
    rated = _with_dimension(spec, {"computation": "weightedrate", "queryprop": "xenr_target"})
    assert any("reads an 'xenr_' property" in d for d in admission_defects(rated))


def test_a_whole_entity_read_is_withheld_with_capture_on(spec: Any, capture: None) -> None:
    from engine.config.loader import admission_defects

    whole = _with_dimension(spec, {"computation": "customcypher", "expression": "size(keys(candidate)) / 100.0"})
    assert any("keys() / properties()" in d for d in admission_defects(whole))
    named = _with_dimension(spec, {"computation": "customcypher", "expression": "candidate.capacity / 100.0"})
    assert not any("keys() / properties()" in d for d in admission_defects(named))


def test_a_promotable_taxonomy_field_links_the_stored_value(
    spec: Any, capture: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.sync.generator import SyncGenerator

    def add(data: dict[str, Any]) -> None:
        data["ontology"]["nodes"][0]["properties"].append({"name": "kind_code", "type": "string"})
        data["sync"]["endpoints"][0]["taxonomyedges"] = [
            {"field": "kind_code", "targetlabel": "Kind", "targetid": "code", "edgetype": "OF_KIND"}
        ]

    pack = _pack_with(spec, add)
    promoted = SyncGenerator(pack).generate_sync_query(endpoint(pack), [])
    assert "n.kind_code" in promoted.split("OF_KIND")[0].rsplit("OPTIONAL MATCH", 1)[1]
    monkeypatch.setattr(settings, "sync_extension_promotion_enabled", False)
    plain = SyncGenerator(pack).generate_sync_query(endpoint(pack), [])
    assert "row.node.kind_code" in plain


def test_the_extensions_report_bounds_its_keys_per_scope() -> None:
    import asyncio

    from engine import handlers

    class Driver:
        def __init__(self) -> None:
            self.queries = 0

        async def execute_query(self, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
            self.queries += 1
            if "count(*)" in cypher:
                assert parameters["max_keys"] == handlers._EXTENSION_REPORT_MAX_KEYS + 1
                return [{"key": f"xenr_k{i:03d}", "count": 1} for i in range(parameters["max_keys"])]
            return [{"value": "v"}]

    driver = Driver()
    found, truncated = asyncio.run(handlers._extension_keys(driver, "db", "(n:Site)", "n"))  # type: ignore[arg-type]
    assert truncated is True
    assert len(found) == handlers._EXTENSION_REPORT_MAX_KEYS
    assert driver.queries == 1 + handlers._EXTENSION_REPORT_MAX_KEYS


@pytest.mark.parametrize(
    "fragment",
    [
        "size(keys(candidate))",
        "properties(n)",
        "size(candidate{.*})",
        "n{ . * }",
        "candidate{.name, .*}",
        "n{.a , . * }",
    ],
)
def test_every_whole_entity_read_form_is_detected(fragment: str) -> None:
    from engine.config.loader import _WHOLE_ENTITY_READ

    assert _WHOLE_ENTITY_READ.search(fragment) is not None


def test_a_line_key_filled_from_the_parent_row_clears_its_stale_confidence(spec: Any, capture: None) -> None:
    pack = _pack_with(spec, lambda data: data["sync"]["endpoints"][0]["childsync"][0].update(fromrow=["direction"]))
    found = SyncRowContract.from_spec(pack, endpoint(pack))
    rows, _ = found.project([eie("s", direction="out", lines=[line("1", "enriched")])])
    item = rows[0]["children"]["lines"][0]
    assert item["direction"] == "out"  # filled from the parent row
    assert item[ITEM_EXTENSIONS]["conf"] == {"direction_confidence": None}


def _with_pii(spec: Any, *names: str) -> Any:
    def mutate(data: dict[str, Any]) -> None:
        compliance = data.get("compliance") or {}
        compliance["pii"] = {"enabled": True, "fields": list(names)}
        data["compliance"] = compliance

    return _pack_with(spec, mutate)


def test_a_pii_named_key_is_never_captured_and_refuses_the_map() -> None:
    found = classify_extensions(
        {"site_id": "s", "ssn": "123-45-6789", "grade": "A"}, DECLARED, TARGETS, frozenset({"ssn"})
    )
    assert found.refusal == REFUSAL_EXTENSION_PROPERTY_REJECTED
    assert "ssn" not in found.captured


def test_a_pii_named_enriched_key_is_refused_and_never_written_as_xenr(spec: Any, capture: None) -> None:
    from engine.sync.row_contract import _pii_fields

    pack = _with_pii(spec, "SSN", "dob")
    assert _pii_fields(pack) == frozenset({"ssn", "dob"})
    admission = admit(
        pack,
        eie("ok", grade="A"),
        eie("pii", ssn="123-45-6789"),
        eie("line", lines=[line("1", "enriched", dob="1970-01-01")]),
    )
    assert [row["site_id"] for row in admission.admitted] == ["ok"]
    assert reasons(admission) == [REFUSAL_EXTENSION_PROPERTY_REJECTED, REFUSAL_EXTENSION_PROPERTY_REJECTED]
    rows, _ = SyncRowContract.from_spec(pack, endpoint(pack)).project(admission.admitted)
    written = repr(rows)
    for leaked in ("xenr_ssn", "xenr_dob", "123-45-6789"):
        assert leaked not in written
    assert extensions_ack(admission, admission.admitted)["extensions"]["rejected_rows"] == 2


def test_a_pack_without_pii_fields_captures_as_before(spec: Any, capture: None) -> None:
    from engine.sync.row_contract import _pii_fields

    assert _pii_fields(spec) == frozenset()
    assert reasons(admit(spec, eie("s", ssn="123"))) == []


def test_promotion_writes_the_enriched_label_on_the_declared_value() -> None:
    from engine.sync import generator as gen

    clauses = "\n".join(gen._promotion_clauses("n", frozenset({"grade"}), frozenset(), declared=frozenset({"grade"})))
    assert (
        "n.grade_provenance = CASE WHEN n.grade IS NULL THEN $provenance_enriched ELSE n.grade_provenance END"
        in clauses
    )
    assert "REMOVE n.xenr_grade, n.xenr_grade_provenance, n.xenr_grade_confidence" in clauses


def test_promotion_keeps_the_captured_label_when_the_pack_declares_its_own_provenance() -> None:
    from engine.sync import generator as gen

    declared = frozenset({"grade", "grade_provenance"})
    clauses = "\n".join(gen._promotion_clauses("n", frozenset({"grade"}), frozenset(), declared=declared))
    assert "n.grade_provenance =" not in clauses
    assert "REMOVE n.xenr_grade, n.xenr_grade_confidence" in clauses
    assert "n.grade = coalesce(n.grade, n.xenr_grade)" in clauses


def test_a_property_with_a_declared_confidence_companion_is_still_promoted(spec: Any, capture: None) -> None:
    from engine.sync.generator import SyncGenerator

    pack = _with_node_props(spec, {"name": "rating", "type": "float"}, {"name": "rating_confidence", "type": "string"})
    found = SyncRowContract.from_spec(pack, endpoint(pack))
    assert "rating" not in found.confidence_targets
    assert "rating" in found.promotion_targets
    assert "rating_confidence" not in found.promotion_targets
    cypher = SyncGenerator(pack).generate_sync_query(endpoint(pack), [])
    assert "n.rating = coalesce(n.rating, n.xenr_rating)" in cypher
    assert "REMOVE n.xenr_rating, n.xenr_rating_provenance\n" in cypher  # the captured confidence stays
    assert "n.rating_confidence = CASE" not in cypher  # the pack's own companion is never assigned


def test_promotion_keeps_a_declared_confidence_companion_and_the_captured_confidence() -> None:
    from engine.sync import generator as gen

    declared = frozenset({"grade", "grade_confidence"})
    clauses = "\n".join(gen._promotion_clauses("n", frozenset({"grade"}), frozenset(), declared=declared))
    assert "n.grade_confidence =" not in clauses
    assert "REMOVE n.xenr_grade, n.xenr_grade_provenance\n" in clauses + "\n"


def test_a_string_without_a_utf8_form_breaks_the_bound_not_the_request(spec: Any, capture: None) -> None:
    from engine.sync.row_contract import extension_value_valid

    assert extension_value_valid("\ud800") is False
    assert extension_value_valid(["ok", "\udfff"]) is False
    admission = admit(spec, eie("ok", grade="A"), eie("bad", grade="\ud800"))
    assert [row["site_id"] for row in admission.admitted] == ["ok"]
    assert reasons(admission) == [REFUSAL_EXTENSION_PROPERTY_REJECTED]


def test_admission_withholds_a_pack_declaring_the_line_metadata_key(spec: Any, capture: None) -> None:
    from engine.config.loader import admission_defects

    declared = _with_node_props(spec, {"name": "_l9_ext", "type": "string"})
    assert any("'_l9_ext'" in defect and "reserved" in defect for defect in admission_defects(declared))


def test_the_line_metadata_key_is_not_reserved_with_capture_off(spec: Any, two_writer: None) -> None:
    from engine.config.loader import admission_defects

    declared = _with_node_props(spec, {"name": "_l9_ext", "type": "string"})
    assert not any("'_l9_ext'" in defect for defect in admission_defects(declared))
