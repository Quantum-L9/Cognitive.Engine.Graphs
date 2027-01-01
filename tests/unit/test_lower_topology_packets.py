"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, l9-ops, topology-packet, l9-domain-operationalization-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-OPERATIONALIZATION-01 slice 1: ``tools/lower_topology_packets.py`` lowers accepted
Topology Packets into ``l9-ops`` sync batches deterministically, keeps the packet's ids, honours the
relationship-evidence row contract, accounts for everything it does not lower, and never reads
absence as retirement.

The bundles built here are SYNTHETIC: minimal ``l9.topology`` 1.2.0 bundles for a fictional owner,
with real digests so the tool's verification runs. The last tests read ``tests/fixtures/l9_ops_topology``: two runs
of the shape of real ones, with every identifier replaced. Real batches name files of private repositories
and never go into this public one.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import validate_native_bytes
from engine.sync.generator import (
    _OPTIONAL_ROW_KEYS,
    _REQUIRED_ROW_KEYS,
    MAX_EVIDENCE_REF_LENGTH,
    MAX_RELATIONSHIP_BATCH,
    MAX_SOURCE_REF_LENGTH,
    RELATIONSHIP_EVIDENCE_SCHEMA,
    admit_versioned_relationship_rows,
    normalize_relationship_rows,
)
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT
from tools import lower_topology_packets as lowering
from tools.vendor.l9_constellation_topology.compact_payload import COMPACT_PAYLOAD_ENCODING

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PACK = DESIGN_PACKS_ROOT / "l9-ops" / "spec.yaml"
EVIDENCE = ROOT / "tests/fixtures/l9_ops_topology/slice-1"
REFRESH = EVIDENCE.parent / "slice-3"
RUN = {"run_id": 7001, "published_at": "2026-12-26T00:58:23Z", "oci_ref": "registry.invalid/packets@sha256:00"}
ALPHA, BETA, GAMMA = "repo:synthetic-org/alpha", "repo:synthetic-org/beta", "repo:synthetic-org/gamma"
REV_A, REV_B = "git:" + "a" * 40, "git:" + "b" * 40
CAP_CMD = "capability:command:" + "1" * 64
CAP_ROUTE = "capability:http-route:" + "2" * 64
CAP_TESTED = "capability:command:" + "3" * 64
CAP_UNRECORDED = "capability:library-export:" + "4" * 64
HIGH = {"conflict_status": "none", "level": "high"}


def _edge(n: int, kind: str, source: str, target: str, evidence: list[str], **extra: Any) -> dict[str, Any]:
    edge = {"edge_id": f"edge:{n:064x}", "edge_type": kind, "source_id": source, "target_id": target}
    edge |= {"evidence_refs": evidence, "confidence": HIGH, "direction": "outbound", "properties": {}}
    return edge | extra


def _evidence(name: str, path: str, line: int | None = 3) -> dict[str, Any]:
    ref = {"source_path": path, "source_revision": REV_A} | ({} if line is None else {"line_number": line})
    return {"evidence_id": f"evidence:{name}", "source_ref": ref}


MORE_LINES = [
    _evidence("workflow_30", ".github/workflows/ci.yml", 30),
    _evidence("workflow_41", ".github/workflows/ci.yml", 41),
    _evidence("other_workflow", ".github/workflows/release.yml", 5),
]


def alpha_edges() -> list[dict[str, Any]]:
    """Every case the tool distinguishes, once."""
    art, orphan = "artifact:" + "a1" * 32, "artifact:" + "ff" * 32
    return [
        _edge(1, "EXPOSES", ALPHA, CAP_CMD, ["evidence:manifest"]),
        _edge(2, "IMPLEMENTS", art, CAP_ROUTE, ["evidence:test", "evidence:route"]),
        _edge(3, "EXPOSES", art, CAP_TESTED, ["evidence:test"]),
        _edge(4, "EXPOSES", ALPHA, CAP_UNRECORDED, ["evidence:noline"]),
        _edge(5, "DEPENDS_ON", art, BETA, ["evidence:workflow"], properties={"basis": "declared"}),
        _edge(6, "DEPENDS_ON", ALPHA, BETA, ["evidence:manifest"], confidence={**HIGH, "level": "medium"}),
        _edge(7, "DEPENDS_ON", ALPHA, GAMMA, ["evidence:manifest"]),
        _edge(8, "DEPENDS_ON", art, ALPHA, ["evidence:manifest"]),
        _edge(9, "DEPENDS_ON", ALPHA, "package:pypi/requests", ["evidence:manifest"]),
        _edge(10, "DEPENDS_ON", ALPHA, BETA, ["evidence:manifest"], confidence={**HIGH, "conflict_status": "open"}),
        _edge(11, "REFERENCES", art, BETA, ["evidence:manifest"], properties={"basis": "inferred"}),
        _edge(12, "CONTAINS", ALPHA, art, ["evidence:manifest"]),
        _edge(13, "EXPOSES", orphan, CAP_CMD, ["evidence:manifest"]),
        _edge(14, "EXPOSES", ALPHA, CAP_CMD, ["evidence:absent"]),
        _edge(15, "DEPENDS_ON", ALPHA, BETA, ["evidence:manifest"], properties={"basis": "inferred"}),
        _edge(16, "EXPOSES", ALPHA, CAP_CMD, ["evidence:manifest"], confidence={**HIGH, "level": "certain"}),
    ]


def compact_document(records: list[Any], evidence_ids: tuple[str, ...] = ()) -> dict[str, Any]:
    """``records`` in the 1.3.0 encoding, written out by hand: one table, for the first path that repeats a value,
    and ``evidence_refs`` as row numbers where ``evidence_ids`` holds the id.

    Topology's encoder is not run here. The layout is its documented one, so the decoder is checked against the
    format and not against its own inverse.
    """
    paths: list[list[str]] = []
    shapes: list[list[int]] = []
    rows: list[list[Any]] = []

    def pairs(value: Any, prefix: list[str]) -> list[tuple[list[str], Any]]:
        if isinstance(value, dict) and value:
            return [pair for key in sorted(value) for pair in pairs(value[key], [*prefix, key])]
        return [(prefix, value)]

    for record in records:
        flat = pairs(record, [])
        if evidence_ids:
            row_of = {identifier: row for row, identifier in enumerate(evidence_ids)}
            flat = [(p, [row_of.get(i, i) for i in v] if p == ["evidence_refs"] else v) for p, v in flat]
        paths += [p for p, _ in flat if p not in paths]
        shape = [paths.index(p) for p, _ in flat]
        shapes += [shape] if shape not in shapes else []
        rows.append([shapes.index(shape), *(v for _, v in flat)])
    tables: list[list[Any] | None] = [None] * len(paths)
    for index in range(len(paths)):
        cells = [(row, 1 + shapes[row[0]].index(index)) for row in rows if index in shapes[row[0]]]
        distinct = [v for n, v in enumerate(r[c] for r, c in cells) if v not in [r[c] for r, c in cells[:n]]]
        if len(distinct) < len(cells):
            tables[index] = distinct
            for row, column in cells:
                row[column] = distinct.index(row[column])
            break
    return {
        "encoding": COMPACT_PAYLOAD_ENCODING,
        "paths": paths,
        "shapes": shapes,
        "tables": tables,
        "rows": rows,
        "derived": [],
        "references": {"evidence_refs": ["evidence", "evidence_id"]} if evidence_ids else {},
        "records_digest": lowering.sha256(lowering.canonical(records) + b"\n"),
    }


def make_bundle(
    root: Path,
    unit: str,
    repositories: dict[str, str],
    edges: list[dict[str, Any]],
    *,
    capabilities: tuple[str, ...] = (),
    seed: str = "0",
    publication: dict[str, Any] | None = None,
    packet_overrides: dict[str, Any] | None = None,
    compact: bool = False,
    coverage: list[dict[str, Any]] | None = None,
    claims: list[dict[str, Any]] | None = None,
    evidence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Write a synthetic bundle under ``root`` and return its index entry."""
    art = "artifact:" + "a1" * 32
    first = next(iter(repositories))
    payloads: dict[str, Any] = {
        "repository_records": [{"repository_id": r, "source_revision": v, "name": r[5:]} for r, v in repositories.items()],
        "capability_records": [
            {"capability_id": c, "name": f"name of {c[:24]}", "description": "synthetic", "exposed_by": [first]}
            for c in capabilities
        ],
        "artifact_records": [{"artifact_id": art, "repository_id": first, "source_path": "src/app.py"}],
        "edge_records": edges,
        "evidence": evidence
        or [
            _evidence("manifest", "pyproject.toml", 19),
            _evidence("route", "src/app.py", 7),
            _evidence("test", "tests/unit/test_app.py"),
            _evidence("noline", "README.md", None),
            _evidence("workflow", ".github/workflows/ci.yml", 12),
            *(MORE_LINES if claims else []),
        ],
        "semantic_claims": claims or [{"claim_id": "claim:1"}, {"claim_id": "claim:2"}],
        "risks": [],
    }  # fmt: skip
    if coverage is not None:
        payloads[lowering.COVERAGE] = coverage
    directory = root / unit.replace("/", "--")
    (directory / "payload").mkdir(parents=True)
    evidence_ids = tuple(e["evidence_id"] for e in payloads["evidence"])
    files, refs, hashes = [], {}, {}
    for name, records in payloads.items():
        path = f"payload/{name.replace('_', '-')}.json"
        data = lowering.canonical(
            compact_document(records, () if name == "evidence" else evidence_ids) if compact else records
        )
        (directory / path).write_bytes(data)
        refs[name], hashes[name] = path, lowering.sha256(data)
        files.append({"path": path, "content_hash": hashes[name]})
    semantic = lowering.sha256(f"{unit}{seed}".encode())
    packet = {
        "packet_id": "packet:" + semantic.removeprefix("sha256:"),
        "packet_type": "l9.topology",
        "packet_version": "1.3.0" if compact else "1.2.0",
        "created_at": "1970-01-01T00:00:00Z",
        "semantic_hash": semantic,
        "artifact_hash": lowering.sha256(semantic.encode()),
        "producer": {"name": "synthetic", "version": "0"},
        "validation": {"status": "passed"},
        "inputs": {
            "repository_model_packets": [{"subject_id": r, "source_revision": v} for r, v in repositories.items()]
        },
        "payload_refs": refs,
        "payload_hashes": hashes,
    } | (packet_overrides or {})
    packet_bytes = lowering.canonical(packet)
    (directory / "packet.json").write_bytes(packet_bytes)
    files.append({"path": "packet.json", "content_hash": lowering.sha256(packet_bytes)})
    manifest = lowering.canonical({"files": files, "packet_id": packet["packet_id"]})
    (directory / "manifest.json").write_bytes(manifest)
    return {
        "unit": unit,
        "bundle": directory.name,
        "manifest_digest": lowering.sha256(manifest),
        "publication": publication or RUN,
    }


def write_index(root: Path, entries: list[dict[str, Any]], name: str = "index.jsonl") -> Path:
    path = root / name
    lines = [json.dumps({"_l9_meta": {}}), *(json.dumps(entry) for entry in entries)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def entries(tmp_path: Path) -> list[dict[str, Any]]:
    caps = (CAP_CMD, CAP_ROUTE, CAP_TESTED)
    return [
        make_bundle(tmp_path, "synthetic-org/alpha", {ALPHA: REV_A}, alpha_edges(), capabilities=caps),
        make_bundle(tmp_path, "synthetic-org/beta", {BETA: REV_B}, []),
    ]


def _lower(root: Path, entries: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    return lowering.lower(lowering.read_index(write_index(root, entries), root))


def _rows(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for payload in payloads if payload["entity_type"] == entity_type for row in payload["batch"]]


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[1:]]


# ── Determinism and replay ─────────────────────────────────────────────────────


def test_replay_is_byte_identical_and_independent_of_input_order(tmp_path: Path, entries: list[dict[str, Any]]) -> None:
    outputs = []
    for name, ordered in (("a", entries), ("b", entries[::-1]), ("c", entries)):
        index = write_index(tmp_path, ordered, f"{name}.jsonl")
        out = tmp_path / f"out-{name}"
        assert (
            lowering.main(
                ["--root", str(tmp_path), "--index", str(index), "--bundle-root", str(tmp_path), "--out", str(out)]
            )
            == 0
        )
        outputs.append({p.name: p.read_bytes() for p in sorted(out.iterdir())})
    assert outputs[0] == outputs[1] == outputs[2]
    assert set(outputs[0]) == {"LOWER-RECEIPT.md", "batches.jsonl", "manifest.jsonl"}


def test_rows_are_sorted_and_batches_follow_sync_order(tmp_path: Path, entries: list[dict[str, Any]]) -> None:
    payloads, _ = _lower(tmp_path, entries)
    assert [p["entity_type"] for p in payloads] == ["repositories", "capabilities", "provides", "depends-on"]
    for payload in payloads:
        key = lowering.NODE_TYPES.get(payload["entity_type"], ("", "evidence_ref"))[1]
        assert [row[key] for row in payload["batch"]] == sorted(row[key] for row in payload["batch"])


# ── Identity ───────────────────────────────────────────────────────────────────


def test_ids_are_the_packets_own(tmp_path: Path, entries: list[dict[str, Any]]) -> None:
    payloads, _ = _lower(tmp_path, entries)
    assert [r["repository_id"] for r in _rows(payloads, "repositories")] == [ALPHA, BETA]
    assert {r["capability_id"] for r in _rows(payloads, "capabilities")} == {CAP_CMD, CAP_ROUTE, CAP_UNRECORDED}
    kinds = {r["capability_id"]: r.get("capability_kind") for r in _rows(payloads, "capabilities")}
    assert kinds == {CAP_CMD: "command", CAP_ROUTE: "http-route", CAP_UNRECORDED: "library-export"}
    packet = _rows(payloads, "repositories")[0]["packet_id"]
    for row in _rows(payloads, "provides") + _rows(payloads, "depends-on"):
        assert row["evidence_ref"].startswith(f"topology:{packet}/edge:")
        assert row["from_id"] == ALPHA


def test_a_later_revision_keeps_node_ids_and_makes_new_evidence_refs(tmp_path: Path) -> None:
    """The generator refuses a reused evidence_ref with different evidence, so the ref names the packet."""
    edges = [_edge(1, "EXPOSES", ALPHA, CAP_CMD, ["evidence:manifest"])]
    first_root, second_root = tmp_path / "first", tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    old = make_bundle(first_root, "synthetic-org/alpha", {ALPHA: REV_A}, edges, capabilities=(CAP_CMD,))
    new = make_bundle(second_root, "synthetic-org/alpha", {ALPHA: REV_B}, edges, capabilities=(CAP_CMD,), seed="1")
    first, _ = _lower(first_root, [old])
    second, _ = _lower(second_root, [new])
    assert _rows(first, "repositories")[0]["repository_id"] == _rows(second, "repositories")[0]["repository_id"]
    assert _rows(first, "capabilities")[0]["capability_id"] == _rows(second, "capabilities")[0]["capability_id"]
    (before,), (after,) = _rows(first, "provides"), _rows(second, "provides")
    assert before["evidence_ref"] != after["evidence_ref"]
    assert (before["source_revision"], after["source_revision"]) == (REV_A, REV_B)
    assert before["evidence_ref"].rsplit("/", 1)[1] == after["evidence_ref"].rsplit("/", 1)[1] == edges[0]["edge_id"]


def test_the_tool_names_no_repository() -> None:
    source = Path(lowering.__file__).read_text(encoding="utf-8")
    assert "Quantum-L9" not in source
    assert "repo:" in source  # only the id prefix


# ── Row contract ───────────────────────────────────────────────────────────────


def _assert_contract(payloads: list[dict[str, Any]]) -> None:
    spec = validate_native_bytes(PACK.read_bytes(), "l9-ops", complete=True)
    assert spec.sync is not None
    endpoints = {e.path.rsplit("/", 1)[-1]: e for e in spec.sync.endpoints}
    declared = {n.label: {p.name: p for p in n.properties} for n in spec.ontology.nodes}
    node_ids: dict[str, set[str]] = {}
    for payload in payloads:
        endpoint, rows = endpoints[payload["entity_type"]], payload["batch"]
        assert 0 < len(rows) <= MAX_RELATIONSHIP_BATCH
        if endpoint.targetnode:
            props = declared[endpoint.targetnode]
            for row in rows:
                assert set(row) <= set(props), row
                assert all(row.get(p.name) is not None for p in props.values() if p.required), row
                assert row["source_class"] == "compiled"
                assert row["record_ref"].startswith(f"topology:{row['packet_id']}:")
                assert row["observed_at"] != lowering.EPOCH
            node_ids.setdefault(endpoint.targetnode, set()).update(r[endpoint.idproperty] for r in rows)
            continue
        assert endpoint.fromnode is not None
        assert endpoint.tonode is not None
        assert endpoint.targetedge == lowering.EDGE_TYPES[payload["entity_type"]]
        normalized = normalize_relationship_rows(rows)  # the generator's own admission of these rows
        assert len(normalized) == len(rows)
        for row in rows:
            assert _REQUIRED_ROW_KEYS | {"source_revision"} == set(row)
            assert set(row) <= _REQUIRED_ROW_KEYS | _OPTIONAL_ROW_KEYS
            assert row["from_id"] in node_ids[endpoint.fromnode], row
            assert row["to_id"] in node_ids[endpoint.tonode], row
            assert row["source_revision"].startswith("git:")
            assert row["source_ref"].startswith("topology:packet:")


def test_every_row_honours_the_pack_and_the_generator_row_contract(
    tmp_path: Path, entries: list[dict[str, Any]]
) -> None:
    payloads, _ = _lower(tmp_path, entries)
    _assert_contract(payloads)
    provides = {r["to_id"]: r for r in _rows(payloads, "provides")}
    packet = _rows(payloads, "repositories")[0]["packet_id"]
    assert provides[CAP_CMD] | {"evidence_ref": ""} == {
        "from_id": ALPHA,
        "to_id": CAP_CMD,
        "evidence_ref": "",
        "source_ref": f"topology:{packet}:pyproject.toml:19",
        "confidence": 0.9,
        "assertion_status": "observed",
        "polarity": "positive",
        "source_revision": REV_A,
    }
    # The first evidence that is not a test file is cited; a source with no line cites the path alone.
    assert provides[CAP_ROUTE]["source_ref"] == f"topology:{packet}:src/app.py:7"
    assert provides[CAP_UNRECORDED]["source_ref"] == f"topology:{packet}:README.md"
    depends = _rows(payloads, "depends-on")
    assert {(r["from_id"], r["to_id"]) for r in depends} == {(ALPHA, BETA)}
    assert sorted((r["confidence"], r["assertion_status"]) for r in depends) == [
        (0.6, "observed"),
        (0.9, "inferred"),
        (0.9, "observed"),
    ]


def test_tool_limits_and_mapping_equal_the_generator_and_the_frozen_lowering() -> None:
    assert lowering.MAX_BATCH == MAX_RELATIONSHIP_BATCH
    assert lowering.MAX_EVIDENCE_REF == MAX_EVIDENCE_REF_LENGTH
    assert lowering.MAX_SOURCE_REF == MAX_SOURCE_REF_LENGTH
    assert lowering.EVIDENCE_SCHEMA == RELATIONSHIP_EVIDENCE_SCHEMA
    spec = importlib.util.spec_from_file_location(
        "l9_org_s2_lower_reference", DESIGN_PACKS_ROOT / "l9-org" / "s2-snapshot" / "lower.py"
    )
    assert spec is not None
    assert spec.loader is not None
    frozen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(frozen)
    assert lowering.COMPILED_EDGE == frozen.COMPILED_EDGE
    assert lowering.LEVEL_CONFIDENCE == frozen.LEVEL_CONFIDENCE
    for path in ("tests/unit/test_x.py", "src/test_y.py", "src/app.py", "pkg/test/data.json", "contest/a.py"):
        assert lowering.is_test_path(path) == frozen.is_test_path(path)


# ── What is not lowered ────────────────────────────────────────────────────────


def test_everything_not_lowered_is_counted_by_kind_and_the_account_balances(
    tmp_path: Path, entries: list[dict[str, Any]]
) -> None:
    _, account = _lower(tmp_path, entries)
    assert account["edges_read"] == len(alpha_edges()) == 16
    assert account["edges_lowered"] == {"provides": 3, "depends-on": 3}
    assert account["edges_not_lowered"] == {
        "CONTAINS repo->artifact": 1,
        "DEPENDS_ON repo->package": 1,
        "DEPENDS_ON artifact->repo (self dependency)": 1,
        "DEPENDS_ON repo->repo (conflicting evidence)": 1,
        "DEPENDS_ON repo->repo (target repository not described by a supplied packet)": 1,
        "EXPOSES artifact->capability (source repository not described by a supplied packet)": 1,
        "EXPOSES artifact->capability (test-only evidence)": 1,
        "EXPOSES repo->capability (no resolvable evidence)": 1,
        "EXPOSES repo->capability (unmapped confidence level)": 1,
        "REFERENCES artifact->repo": 1,
    }
    assert sum(account["edges_lowered"].values()) + sum(account["edges_not_lowered"].values()) == 16
    # CAP_TESTED has a record but only test evidence: no Capability row, and it is counted.
    assert account["capability_records_without_a_lowered_provides"] == 1
    assert account["payload_records_not_lowered"] == {
        "artifact_records": 2,
        "evidence": 10,
        "risks": 0,
        "semantic_claims": 4,
    }


def test_the_receipt_states_the_account(tmp_path: Path, entries: list[dict[str, Any]]) -> None:
    bundles = lowering.read_index(write_index(tmp_path, entries), tmp_path)
    payloads, account = lowering.lower(bundles)
    rows = lowering.manifest_rows(bundles, payloads, account)
    head = rows[0]
    assert head["counts"] == {"Capability": 3, "DEPENDS_ON": 3, "PROVIDES": 3, "Repository": 2}
    assert head["not_lowered"] == account
    assert [i["repositories"] for i in head["inputs"]] == [
        [{"repository_id": ALPHA, "source_revision": REV_A}],
        [{"repository_id": BETA, "source_revision": REV_B}],
    ]
    assert all(i["publication"]["published_at"] == RUN["published_at"] for i in head["inputs"])
    assert rows[-1]["content"] == lowering.expected_content(payloads)
    text = lowering.render_receipt(rows)
    for kind, count in account["edges_not_lowered"].items():
        assert f"| {kind} | {count} |" in text
    assert "Withdrawals emitted: 0." in text
    assert lowering.NO_RETIREMENT in text


# ── Absence is not retirement ──────────────────────────────────────────────────


def test_a_packet_that_drops_a_fact_emits_no_withdrawal(tmp_path: Path) -> None:
    full_root, thin_root = tmp_path / "full", tmp_path / "thin"
    full_root.mkdir()
    thin_root.mkdir()
    edges = alpha_edges()
    full = [
        make_bundle(full_root, "synthetic-org/alpha", {ALPHA: REV_A}, edges, capabilities=(CAP_CMD, CAP_ROUTE)),
        make_bundle(full_root, "synthetic-org/beta", {BETA: REV_B}, []),
    ]
    # The later packet carries one edge only, and the beta packet is not supplied at all.
    thin = [make_bundle(thin_root, "synthetic-org/alpha", {ALPHA: REV_B}, edges[:1], capabilities=(CAP_CMD,), seed="1")]
    before, _ = _lower(full_root, full)
    bundles = lowering.read_index(write_index(thin_root, thin), thin_root)
    after, account = lowering.lower(bundles)
    assert len(_rows(before, "provides")) == 3
    assert [p["entity_type"] for p in after] == ["repositories", "capabilities", "provides"]
    assert [r["to_id"] for r in _rows(after, "provides")] == [CAP_CMD]
    text = json.dumps(after)
    for dropped in (CAP_ROUTE, CAP_UNRECORDED, BETA):
        assert dropped not in text
    for row in (r for p in after for r in p["batch"]):
        assert not {"op", "reason", "evidence_version", "_withdrawn", "withdrawn"} & set(row)
    assert account["edges_not_lowered"] == {}
    head = lowering.manifest_rows(bundles, after, account)[0]
    assert head["withdrawals_emitted"] == 0
    assert head["retirement"] == lowering.NO_RETIREMENT


# ── Delta and superseded evidence (opt-in) ───────────────────────────────


def _two_runs(tmp_path: Path, published_at: str = "2026-12-27T00:00:00Z") -> tuple[Path, Path, Path]:
    """An earlier run's output, and the index and root of a later one that moves alpha and reuses beta."""
    old_root, new_root = tmp_path / "old", tmp_path / "new"
    old_root.mkdir()
    new_root.mkdir()
    later = {**RUN, "run_id": 7002, "published_at": published_at}
    beta_edges = [_edge(20, "EXPOSES", BETA, CAP_TESTED, ["evidence:manifest"])]
    caps = (CAP_CMD, CAP_ROUTE)
    old = [
        make_bundle(old_root, "synthetic-org/alpha", {ALPHA: REV_A}, alpha_edges(), capabilities=caps),
        make_bundle(old_root, "synthetic-org/beta", {BETA: REV_B}, beta_edges),
    ]
    # The later alpha packet re-states CAP_CMD (same edge id) and the dependency on beta (a new edge id) only.
    edges = [alpha_edges()[0], _edge(21, "DEPENDS_ON", ALPHA, BETA, ["evidence:manifest"])]
    new = [
        make_bundle(
            new_root, "synthetic-org/alpha", {ALPHA: REV_B}, edges, capabilities=caps, seed="1", publication=later
        ),
        make_bundle(new_root, "synthetic-org/beta", {BETA: REV_B}, beta_edges, publication=later),
    ]
    first = tmp_path / "out-old"
    index = write_index(old_root, old)
    assert (
        lowering.main(
            ["--root", str(tmp_path), "--index", str(index), "--bundle-root", str(old_root), "--out", str(first)]
        )
        == 0
    )
    return first, write_index(new_root, new), new_root


def test_withdraw_superseded_names_only_restated_facts_and_changes_no_batch(tmp_path: Path) -> None:
    first, index, root = _two_runs(tmp_path)
    base = ["--root", str(tmp_path), "--index", str(index), "--bundle-root", str(root)]
    plain, opted = tmp_path / "plain", tmp_path / "opted"
    assert lowering.main([*base, "--out", str(plain)]) == 0
    assert lowering.main([*base, "--previous", str(first), "--withdraw-superseded", "--out", str(opted)]) == 0
    assert {p.name for p in plain.iterdir()} == {"LOWER-RECEIPT.md", "batches.jsonl", "manifest.jsonl"}
    assert (plain / "batches.jsonl").read_bytes() == (opted / "batches.jsonl").read_bytes()

    earlier, payloads = _jsonl(first / "batches.jsonl"), _jsonl(opted / "withdrawals.jsonl")
    old_refs = {r["evidence_ref"]: r for t in ("provides", "depends-on") for r in _rows(earlier, t)}
    for payload in payloads:
        rows, refusals = admit_versioned_relationship_rows(
            payload["batch"], lowering.EDGE_TYPES[payload["entity_type"]]
        )
        assert len(rows) == len(payload["batch"])
        assert refusals == []
        for row in payload["batch"]:
            old = old_refs[row["evidence_ref"]]
            assert (row["from_id"], row["to_id"]) == (old["from_id"], old["to_id"])
            assert (row["reason"], row["evidence_version"]) == ("source_invalidated", 1798329600)
    # CAP_ROUTE and CAP_UNRECORDED are absent from the later packet, and beta's packet was reused: none is withdrawn.
    assert [r["to_id"] for r in _rows(payloads, "provides")] == [CAP_CMD]
    assert [r["to_id"] for r in _rows(payloads, "depends-on")] == [BETA] * 3
    head = _jsonl(opted / "manifest.jsonl")[0]
    assert (head["withdrawals_emitted"], head["retirement"]) == (4, lowering.SUPERSEDED_ONLY)

    (change,) = _jsonl(opted / "delta.jsonl")
    assert list(change["units"]["moved"]) == ["synthetic-org/alpha"]
    assert change["units"]["reused"] == ["synthetic-org/beta"]
    assert change["nodes"]["Capability"]["only_in_previous"] == [CAP_ROUTE, CAP_UNRECORDED]
    provides = change["edges"]["PROVIDES"]
    assert provides["facts_only_in_previous"] == [[ALPHA, CAP_ROUTE], [ALPHA, CAP_UNRECORDED]]
    assert provides["evidence_rows"] == {"previous": 4, "current": 2, "unchanged": 1, "new": 1, "superseded": 1}
    assert change["only_in_previous_means"] == lowering.ONLY_IN_PREVIOUS


def test_supersession_needs_a_newer_publication_and_an_earlier_run(tmp_path: Path, capsys: Any) -> None:
    first, index, root = _two_runs(tmp_path, published_at=RUN["published_at"])
    base = ["--root", str(tmp_path), "--index", str(index), "--bundle-root", str(root), "--out", str(tmp_path / "out")]
    assert lowering.main([*base, "--previous", str(first)]) == 1
    assert "not newer than the previous one" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
    with pytest.raises(SystemExit):
        lowering.main([*base, "--withdraw-superseded"])


def test_the_committed_delta_is_the_one_between_the_committed_runs() -> None:
    runs = [{name: _jsonl(run / f"{name}.jsonl") for name in ("manifest", "batches")} for run in (EVIDENCE, REFRESH)]
    (change,) = _jsonl(REFRESH / "delta.jsonl")
    assert change == lowering.delta(*runs)
    assert (len(change["units"]["moved"]), len(change["units"]["reused"])) == (5, 8)
    assert runs[1]["manifest"][-1]["content"] == lowering.expected_content(runs[1]["batches"])
    assert (REFRESH / "LOWER-RECEIPT.md").read_text(encoding="utf-8") == lowering.render_receipt(
        runs[1]["manifest"], "slice-3"
    )
    _assert_contract(runs[1]["batches"])


# ── Refusals ───────────────────────────────────────────────────────────────────


def _refused(root: Path, entries: list[dict[str, Any]], match: str) -> None:
    with pytest.raises(lowering.LoweringError, match=match):
        _lower(root, entries)


def test_a_bundle_that_is_not_the_published_accepted_packet_is_refused(tmp_path: Path) -> None:
    edges = [_edge(1, "EXPOSES", ALPHA, CAP_CMD, ["evidence:manifest"])]

    def build(name: str, **kwargs: Any) -> tuple[Path, dict[str, Any]]:
        root = tmp_path / name
        root.mkdir()
        return root, make_bundle(root, "synthetic-org/alpha", {ALPHA: REV_A}, edges, **kwargs)

    root, entry = build("digest")
    _refused(root, [entry | {"manifest_digest": "sha256:" + "0" * 64}], "its publication recorded")
    root, entry = build("tamper")
    (root / entry["bundle"] / "payload" / "edge-records.json").write_bytes(b"[]")
    _refused(root, [entry], "not the file its manifest lists")
    root, entry = build("unaccepted", packet_overrides={"validation": {"status": "failed"}})
    _refused(root, [entry], "not an accepted packet")
    root, entry = build("version", packet_overrides={"packet_version": "1.1.0"})
    _refused(root, [entry], r"not an l9\.topology 1\.2\.0 or 1\.3\.0 or 1\.4\.0 packet")
    root, entry = build("escape")
    _refused(root, [entry | {"bundle": "../digest/synthetic-org--alpha"}], "under --bundle-root")


@pytest.mark.parametrize(
    ("publication", "match"),
    [
        ({"run_id": 1}, "published_at is required"),
        ({"run_id": 1, "published_at": "1970-01-01T00:00:00Z"}, "fixed created_at"),
        ({"run_id": 1, "published_at": "1970-01-01T00:00:00+00:00"}, "fixed created_at"),
        ({"run_id": 1, "published_at": "2026-12-26T00:58:23"}, "UTC offset"),
        ({"run_id": 1, "published_at": "yesterday"}, "not ISO-8601"),
        ({"published_at": "2026-12-26T00:58:23Z"}, "publication.run_id"),
    ],
)
def test_observation_time_is_the_publication_never_the_packet_created_at(
    tmp_path: Path, publication: dict[str, Any], match: str
) -> None:
    entry = make_bundle(tmp_path, "synthetic-org/alpha", {ALPHA: REV_A}, [], publication=publication)
    _refused(tmp_path, [entry], match)


def test_published_at_reaches_every_node_row(tmp_path: Path, entries: list[dict[str, Any]]) -> None:
    payloads, _ = _lower(tmp_path, entries)
    nodes = _rows(payloads, "repositories") + _rows(payloads, "capabilities")
    assert {(r["observed_at"], r["publication_run_id"]) for r in nodes} == {("2026-12-26T00:58:23Z", "7001")}


def test_one_repository_in_two_packets_is_refused(tmp_path: Path) -> None:
    entries = [
        make_bundle(tmp_path, "synthetic-org/alpha", {ALPHA: REV_A}, []),
        make_bundle(tmp_path, "synthetic-org/pair", {BETA: REV_B, ALPHA: REV_B}, []),
    ]
    _refused(tmp_path, entries, "more than one supplied packet")


def test_a_repository_whose_revision_is_not_its_packet_input_is_refused(tmp_path: Path) -> None:
    inputs = {"repository_model_packets": [{"subject_id": ALPHA, "source_revision": REV_B}]}
    entry = make_bundle(tmp_path, "synthetic-org/alpha", {ALPHA: REV_A}, [], packet_overrides={"inputs": inputs})
    _refused(tmp_path, [entry], "no source revision matching its packet input")


# ── The committed receipt of the real published packets ────────────────────────


def test_committed_receipt_is_consistent_and_its_batches_honour_the_contract() -> None:
    payloads = _jsonl(EVIDENCE / "batches.jsonl")
    manifest = _jsonl(EVIDENCE / "manifest.jsonl")
    head, tail = manifest[0], manifest[-1]
    assert head["schema"] == lowering.SCHEMA
    assert head["tenant"] == "l9-ops"
    for entry, payload in zip(manifest[1:-1], payloads, strict=True):
        assert entry["sha256"] == lowering.sha256(lowering.canonical(payload))
    assert tail["content"] == lowering.expected_content(payloads)
    assert tail["content_sha256"] == lowering.sha256(lowering.canonical(tail["content"]))
    assert (EVIDENCE / "LOWER-RECEIPT.md").read_text(encoding="utf-8") == lowering.render_receipt(manifest, "slice-1")
    _assert_contract(payloads)
    account = head["not_lowered"]
    assert sum(account["edges_lowered"].values()) + sum(account["edges_not_lowered"].values()) == account["edges_read"]
    assert head["withdrawals_emitted"] == 0


def test_committed_receipt_binds_every_row_to_a_published_packet_and_revision() -> None:
    payloads = _jsonl(EVIDENCE / "batches.jsonl")
    head = _jsonl(EVIDENCE / "manifest.jsonl")[0]
    index = {e["unit"]: e for e in _jsonl(EVIDENCE / "publication-index.jsonl")}
    revisions: dict[str, str] = {}
    packet_of: dict[str, str] = {}
    for item in head["inputs"]:
        published = index[item["unit"]]
        assert item["manifest_digest"] == published["manifest_digest"]
        assert item["publication"]["run_id"] == str(published["publication"]["run_id"])
        assert item["publication"]["published_at"] == published["publication"]["published_at"] != lowering.EPOCH
        assert (item["packet_type"], item["packet_version"]) == ("l9.topology", "1.2.0")
        for repo in item["repositories"]:
            revisions[repo["repository_id"]] = repo["source_revision"]
            packet_of[repo["repository_id"]] = item["packet_id"]
    assert {r["repository_id"]: r["revision"] for r in _rows(payloads, "repositories")} == revisions
    for row in _rows(payloads, "provides") + _rows(payloads, "depends-on"):
        assert row["source_revision"] == revisions[row["from_id"]]
        assert row["evidence_ref"].startswith(f"topology:{packet_of[row['from_id']]}/edge:")


def test_no_lowered_run_is_committed_in_this_public_repository() -> None:
    """A real run names files, routes and revisions of private repositories (removed on 2026-12-30)."""
    campaign = ROOT / "docs/campaigns/l9-domain-operationalization-01-12-26-26"
    assert sorted(p.name for p in campaign.rglob("*") if p.is_file() and p.suffix != ".md") == []
    fixtures = [p.read_text(encoding="utf-8") for p in EVIDENCE.parent.rglob("*") if p.is_file()]
    assert fixtures
    assert not [text for text in fixtures if "quantum-l9" in text.lower()]


@pytest.mark.parametrize("option", ["--index", "--out", "--previous"])
def test_a_path_outside_the_root_is_refused_and_writes_nothing(
    option: str, tmp_path: Path, entries: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    paths = {"--index": write_index(root, entries), "--out": root / "out", "--previous": root / "earlier"}
    paths[option] = root / ".." / "outside"
    if option == "--index":
        paths[option].write_text(paths["--out"].name, encoding="utf-8")
    argv = ["--root", str(root), "--bundle-root", str(tmp_path)]
    for name, path in paths.items():
        if name != "--previous" or option == "--previous":
            argv += [name, str(path)]
    assert lowering.main(argv) == 1
    assert f"{option} must stay under --root" in capsys.readouterr().err
    assert not (root / "out").exists()
    assert option == "--index" or not (tmp_path / "outside").exists()


VENDORED = ROOT / "tools/vendor/l9_constellation_topology"


def _rewrite_payload(root: Path, entry: dict[str, Any], name: str, document: Any) -> None:
    """Replace one payload file and re-seal the bundle, so only the payload's content can be refused."""
    directory = root / entry["bundle"]
    packet = json.loads((directory / "packet.json").read_bytes())
    data = lowering.canonical(document)
    (directory / packet["payload_refs"][name]).write_bytes(data)
    packet["payload_hashes"][name] = lowering.sha256(data)
    (directory / "packet.json").write_bytes(lowering.canonical(packet))
    manifest = json.loads((directory / "manifest.json").read_bytes())
    for item in manifest["files"]:
        item["content_hash"] = lowering.sha256((directory / item["path"]).read_bytes())
    (directory / "manifest.json").write_bytes(lowering.canonical(manifest))
    entry["manifest_digest"] = lowering.sha256((directory / "manifest.json").read_bytes())


def _alpha(root: Path, *, compact: bool) -> dict[str, Any]:
    root.mkdir()
    caps = (CAP_CMD, CAP_ROUTE, CAP_TESTED)
    return make_bundle(root, "synthetic-org/alpha", {ALPHA: REV_A}, alpha_edges(), capabilities=caps, compact=compact)


def test_the_vendored_decoder_is_the_file_its_source_names() -> None:
    source = json.loads((VENDORED / "SOURCE.json").read_text(encoding="utf-8"))
    assert source["repository"] == "Quantum-L9/l9-constellation-topology"
    assert len(source["revision"]) == 40
    assert lowering.sha256((VENDORED / "compact_payload.py").read_bytes()) == source["sha256"]


def test_the_same_packet_in_both_encodings_lowers_to_the_same_bytes(tmp_path: Path) -> None:
    outputs, heads = [], []
    for name, compact in (("plain", False), ("compact", True)):
        root = tmp_path / name
        index = write_index(root, [_alpha(root, compact=compact)])
        out = root / "out"
        argv = ["--root", str(tmp_path), "--index", str(index), "--bundle-root", str(root), "--out", str(out)]
        assert lowering.main(argv) == 0
        head, *rest = lowering._read_jsonl(out / "manifest.jsonl")
        outputs.append(((out / "batches.jsonl").read_bytes(), rest))
        heads.append(head)
    assert outputs[0] == outputs[1]
    # The receipt's input block names the files that were read, so it is the one thing that may differ.
    inputs = [head.pop("inputs")[0] for head in heads]
    assert heads[0] == heads[1]
    differing = {key for key in inputs[0] if inputs[0][key] != inputs[1][key]}
    assert differing == {"manifest_digest", "packet_version", "payload_sha256"}


def test_lowering_leaves_decoded_records_unchanged(tmp_path: Path) -> None:
    root = tmp_path / "compact"
    bundles = lowering.read_index(write_index(tmp_path, [_alpha(root, compact=True)]), root)
    before = lowering.canonical(bundles[0].payloads)
    lowering.lower(bundles)
    assert lowering.canonical(bundles[0].payloads) == before


@pytest.mark.parametrize(
    ("compact", "document", "reason"),
    [
        (True, [], "payload is not l9.topology-payload-compact/v1"),
        (True, {**compact_document([{"a": 1}]), "rows": [[7, 1]]}, "starts with a shape index"),
        (True, {**compact_document([{"a": 1}]), "rows": [[0, 2]]}, "do not match the payload's records digest"),
        (False, compact_document([{"a": 1}]), "of a 1.2.0 packet is not a list of records"),
    ],
)
def test_a_payload_in_the_wrong_encoding_is_refused(compact: bool, document: Any, reason: str, tmp_path: Path) -> None:
    root = tmp_path / "bundles"
    entry = _alpha(root, compact=compact)
    _rewrite_payload(root, entry, "semantic_claims", document)  # a payload that is only counted is decoded too
    index = write_index(tmp_path, [entry])
    with pytest.raises(lowering.LoweringError, match=reason):
        lowering.read_index(index, root)


@pytest.mark.parametrize("version", ["1.1.0", "1.3.1", "1.4.1", "1.5.0", "2.0.0", "1.3"])
def test_any_other_packet_version_is_refused(version: str, tmp_path: Path) -> None:
    entry = make_bundle(
        tmp_path, "synthetic-org/alpha", {ALPHA: REV_A}, [], packet_overrides={"packet_version": version}, compact=True
    )
    index = write_index(tmp_path, [entry])
    with pytest.raises(lowering.LoweringError, match=r"not an l9\.topology 1\.2\.0 or 1\.3\.0 or 1\.4\.0 packet"):
        lowering.read_index(index, tmp_path)


def _coverage(scope: str, **families: str) -> dict[str, Any]:
    """One 1.4.0 coverage record (Topology ``domain/coverage.py``) with the given family statuses."""
    return {
        "scope_id": scope,
        "source_packet_id": "packet:" + "c" * 64,
        "source_semantic_hash": "sha256:" + "d" * 64,
        "coverage_policy": "l9.interpretation-coverage/v1",
        "coverage": "partial",
        "tracked_tree_oid": "e" * 40,
        "tracked_object_format": "sha1",
        "tracked_coverage_receipt_sha256": "f" * 64,
        "families": [
            {
                "family_id": name,
                "extractor_ids": [f"{name}/v1"],
                "consulted": status != "not_consulted",
                "files_claimed": 3,
                "files_skipped": {"secret_path": 0, "over_size_limit": 0},
                "assertion_count": 2,
                "scope_status": status,
            }
            for name, status in families.items()
        ],
    }


def _index_with_coverage(
    root: Path,
    coverage: list[dict[str, Any]] | None,
    version: str = "1.4.0",
    edges: list[dict[str, Any]] | None = None,
    **options: Any,
) -> Path:
    """One compact alpha bundle under ``root`` and the index that names it."""
    root.mkdir()
    entry = make_bundle(
        root,
        "synthetic-org/alpha",
        {ALPHA: REV_A},
        alpha_edges() if edges is None else edges,
        capabilities=(CAP_CMD, CAP_ROUTE, CAP_TESTED),
        compact=True,
        coverage=coverage,
        packet_overrides={"packet_version": version},
        **options,
    )
    return write_index(root, [entry])


def test_a_1_4_0_packet_lowers_as_1_3_0_and_its_coverage_is_kept_per_family(tmp_path: Path) -> None:
    old, new = tmp_path / "old", tmp_path / "new"
    earlier = lowering.read_index(_index_with_coverage(old, None, "1.3.0"), old)
    stated = [_coverage(ALPHA, prose="complete", workflow="partial")]
    later = lowering.read_index(_index_with_coverage(new, stated), new)
    (batches, before), (batches_1_4, account) = lowering.lower(earlier), lowering.lower(later)
    assert batches_1_4 == batches
    assert account["payload_records_not_lowered"].pop(lowering.COVERAGE) == 1
    assert account == before
    head = lowering.manifest_rows(later, batches_1_4, account)[0]
    assert head["inputs"][0]["scope_coverage"] == [
        {
            "repository_id": ALPHA,
            "source_packet_id": "packet:" + "c" * 64,
            "coverage_policy": "l9.interpretation-coverage/v1",
            "coverage": "partial",
            "tracked_tree_oid": "e" * 40,
            "families": {"prose": "complete", "workflow": "partial"},
        }
    ]
    assert "scope_coverage" not in lowering.manifest_rows(earlier, batches, before)[0]["inputs"][0]


@pytest.mark.parametrize("families", [{"prose": "complete", "workflow": "not_consulted"}, {}], ids=["stated", "none"])
def test_coverage_over_no_source_tree_is_lowered_and_reported_as_partial(
    tmp_path: Path, families: dict[str, str]
) -> None:
    """Topology leaves ``tracked_tree_oid`` out when the producer bound none; the packet is lowered as any other."""
    bound = _coverage(ALPHA, **families) | {"coverage": "complete"}
    unbound = {key: value for key, value in bound.items() if not key.startswith("tracked_")}
    roots = (tmp_path / "bound", tmp_path / "unbound")
    with_tree, without = (
        lowering.read_index(_index_with_coverage(root, [record]), root)
        for root, record in zip(roots, (bound, unbound), strict=True)
    )
    (expected, _), (batches, account) = lowering.lower(with_tree), lowering.lower(without)
    edges = [[p for p in run if p["entity_type"] in lowering.EDGE_TYPES] for run in (expected, batches)]
    assert [len(p["batch"]) for p in edges[1]] == [len(p["batch"]) for p in edges[0]] != []
    (kept,) = lowering.manifest_rows(without, batches, account)[0]["inputs"][0]["scope_coverage"]
    assert kept["tracked_tree_oid"] is None
    assert kept["coverage"] == "partial"
    assert kept["families"] == {**families, **({"prose": "partial"} if families else {})}
    (stated,) = lowering.manifest_rows(with_tree, expected, account)[0]["inputs"][0]["scope_coverage"]
    assert (stated["coverage"], stated["families"]) == ("complete", families)  # bound to a tree: as stated


@pytest.mark.parametrize(
    ("version", "coverage", "reason"),
    [
        ("1.4.0", None, r"a 1\.4\.0 packet omits scope_coverage_records"),
        ("1.3.0", [_coverage(ALPHA)], r"a 1\.3\.0 packet declares scope_coverage_records"),
        ("1.4.0", [], r"names \[\], the packet read"),
        ("1.4.0", [_coverage(BETA, prose="complete")], r"synthetic-org/beta'\], the packet read"),
        ("1.4.0", [_coverage(ALPHA), _coverage(ALPHA)], "the packet read"),
    ],
)
def test_coverage_that_disagrees_with_its_packet_is_refused(
    version: str, coverage: list[dict[str, Any]] | None, reason: str, tmp_path: Path
) -> None:
    root = tmp_path / "bundles"
    index = _index_with_coverage(root, coverage, version)
    with pytest.raises(lowering.LoweringError, match=reason):
        lowering.read_index(index, root)


def test_a_fact_missing_from_a_fully_covered_packet_is_still_not_withdrawn(tmp_path: Path) -> None:
    """Coverage is evidence for a later decision (Topology ADR-0041); this tool takes none on it."""
    complete = [_coverage(ALPHA, prose="complete") | {"coverage": "complete"}]
    later = {**RUN, "run_id": 7002, "published_at": "2026-12-27T00:00:00Z"}
    first, second = tmp_path / "first", tmp_path / "second"
    runs = (
        (first, _index_with_coverage(first, complete), []),
        (
            second,
            _index_with_coverage(second, complete, edges=[], seed="1", publication=later),
            ["--previous", str(first / "out"), "--withdraw-superseded"],
        ),
    )
    for root, index, more in runs:
        argv = ["--root", str(tmp_path), "--index", str(index), "--bundle-root", str(root), "--out", str(root / "out")]
        assert lowering.main([*argv, *more]) == 0
    assert _jsonl(second / "out" / "withdrawals.jsonl") == []


# ── Dependencies that Topology states as claims ──────────────────────────────

ARTIFACT = "artifact:" + "a1" * 32


def _claim(n: int, predicate: str, stated: str, subject: str = ALPHA, **extra: Any) -> dict[str, Any]:
    claim = {"claim_id": f"claim:{n:064x}", "predicate": predicate, "object": stated, "subject_id": subject}
    return claim | {"evidence_refs": ["evidence:workflow"], "confidence": HIGH} | extra


def _dependencies(root: Path, claims: list[dict[str, Any]], **options: Any) -> tuple[list[dict[str, Any]], Any]:
    root.mkdir(exist_ok=True)
    alpha = make_bundle(root, "synthetic-org/alpha", {ALPHA: REV_A}, [], claims=claims, **options)
    return _lower(root, [alpha, make_bundle(root, "synthetic-org/beta", {BETA: REV_B}, [])])


@pytest.mark.parametrize(
    ("predicate", "stated", "kind"),
    [
        ("package.dependency_repository", "beta-lib -> synthetic-org/beta", "package"),
        ("package.optional_dependency_repository", "dev: beta-lib -> synthetic-org/beta", "package"),
        ("package.group_dependency_repository", "node: beta-lib -> synthetic-org/beta", "package"),
        ("source.download_repository", "synthetic-org/beta via releases", "package"),
        ("vendored.source_repository", "tools/vendor/beta -> synthetic-org/beta", "package"),
        ("workflow.checkout_executed", "build: Synthetic-Org/Beta via install", "executed_checkout"),
        ("workflow.checkout_repository", "synthetic-org/beta", "checkout_only"),
        ("workflow.uses_action", "synthetic-org/beta/.github/actions/x@v1", "action"),
        ("workflow.uses_action", "synthetic-org/beta@v1", "action"),
        ("workflow.uses_reusable_workflow", "synthetic-org/beta/.github/workflows/x.yml@v1", "reusable_workflow"),
    ],
)
def test_a_claim_that_names_a_described_repository_gives_a_reference(
    predicate: str, stated: str, kind: str, tmp_path: Path
) -> None:
    payloads, account = _dependencies(tmp_path, [_claim(1, predicate, stated, ARTIFACT)])
    _assert_contract(payloads)
    (record,) = _rows(payloads, "references")
    packet = record["packet_id"]
    assert {k: v for k, v in record.items() if k != "reference_id"} == {
        "declaring_repository_id": ALPHA,
        "repository_id": BETA,
        "reference_kind": kind,
        "source_path": ".github/workflows/ci.yml",
        "source_line": 12,
        "revision": REV_A,
        "packet_id": packet,
        "publication_run_id": "7001",
        "observed_at": RUN["published_at"],
        "source_class": "compiled",
        "record_ref": f"topology:{packet}:semantic-claims#claim:{1:064x}",
    }
    ends = [(r["to_id"]) for t in ("reference-declared-in", "reference-to") for r in _rows(payloads, t)]
    assert ends == [ALPHA, BETA]
    # A checkout shows presence, not use: it is recorded and makes no dependency.
    dependency = [] if kind == "checkout_only" else [(ALPHA, BETA)]
    assert [(r["from_id"], r["to_id"]) for r in _rows(payloads, "depends-on")] == dependency
    assert (account["dependency_claims_read"], account["dependency_claims_lowered"]) == (1, 1)
    assert account["payload_records_not_lowered"]["semantic_claims"] == 2  # beta's own two


@pytest.mark.parametrize(
    ("predicate", "stated"),
    [
        ("workflow.checkout_repository", "synthetic-org/beta-tools"),  # a longer name is another repository
        ("workflow.checkout_repository", "other-org/beta"),
        ("workflow.checkout_repository", "beta"),
        ("workflow.checkout_repository", "synthetic-org/alpha"),  # itself
        ("workflow.uses_action", "synthetic-org/beta/.github/actions/x"),  # not the predicate's form
        ("workflow.checkout_executed", "build: synthetic-org/beta via reading"),
        ("source.download_repository", "synthetic-org/beta via issues"),  # no content is taken
        ("workflow.checkout_ref", "synthetic-org/beta"),  # not in the closed list
        ("json.value", "synthetic-org/beta"),
    ],
)
def test_only_an_exact_name_in_a_listed_claim_counts(predicate: str, stated: str, tmp_path: Path) -> None:
    payloads, account = _dependencies(tmp_path, [_claim(1, predicate, stated)])
    assert not _rows(payloads, "references") + _rows(payloads, "depends-on")
    assert account["dependency_claims_read"] == 0


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ({"confidence": {**HIGH, "conflict_status": "possible"}}, "conflicting evidence"),
        ({"evidence_refs": ["evidence:test"]}, "test-only evidence"),
        ({"evidence_refs": ["evidence:absent"]}, "no resolvable evidence"),
    ],
)
def test_a_claim_without_clean_evidence_is_counted_not_lowered(
    extra: dict[str, Any], reason: str, tmp_path: Path
) -> None:
    claims = [_claim(1, "workflow.checkout_repository", "synthetic-org/beta", **extra)]
    payloads, account = _dependencies(tmp_path, claims)
    assert not _rows(payloads, "references") + _rows(payloads, "depends-on")
    assert account["dependency_claims_not_lowered"] == {f"workflow.checkout_repository ({reason})": 1}


def test_one_line_that_two_claims_state_is_one_record_and_a_later_packet_updates_it(tmp_path: Path) -> None:
    claims = [_claim(n, "workflow.checkout_repository", "synthetic-org/beta") for n in (1, 2)]
    before, _ = _dependencies(tmp_path / "a", claims)
    after, _ = _dependencies(tmp_path / "b", claims, seed="1")
    (old,), (new,) = _rows(before, "references"), _rows(after, "references")
    assert old["reference_id"] == new["reference_id"]
    assert old["packet_id"] != new["packet_id"]
    assert len(_rows(before, "reference-to")) == 1


ACTION = "synthetic-org/beta/.github/actions/{}@v1"


def _lines(payloads: list[dict[str, Any]]) -> dict[tuple[str, int], str]:
    return {(r["source_path"], r["source_line"]): r["reference_id"] for r in _rows(payloads, "references")}


def test_every_line_that_names_a_repository_is_a_reference(tmp_path: Path) -> None:
    # Two actions in one file, one of them used twice there and once in another file.
    everywhere = ["evidence:workflow_41", "evidence:workflow", "evidence:other_workflow"]
    claims = [
        _claim(1, "workflow.uses_action", ACTION.format("x"), evidence_refs=everywhere),
        _claim(2, "workflow.uses_action", ACTION.format("y"), evidence_refs=["evidence:workflow_30"]),
    ]
    payloads, account = _dependencies(tmp_path, claims)
    _assert_contract(payloads)
    ci, release = ".github/workflows/ci.yml", ".github/workflows/release.yml"
    assert sorted(_lines(payloads)) == [(ci, 12), (ci, 30), (ci, 41), (release, 5)]
    stated = {r["source_line"]: r["record_ref"][-1] for r in _rows(payloads, "references")}
    assert stated == {12: "1", 30: "2", 41: "1", 5: "1"}
    assert len(set(_lines(payloads).values())) == len(_rows(payloads, "reference-to")) == 4
    assert account["dependency_claims_lowered"] == len(_rows(payloads, "depends-on")) == 2


def test_a_line_that_moves_keeps_its_reference_and_a_new_one_after_it_changes_none(tmp_path: Path) -> None:
    def ids(name: str, *lines: str) -> list[str]:
        claim = _claim(1, "workflow.uses_action", ACTION.format("x"), evidence_refs=[f"evidence:{n}" for n in lines])
        return [i for _, i in sorted(_lines(_dependencies(tmp_path / name, [claim])[0]).items())]

    one, moved = ids("one", "workflow"), ids("moved", "workflow_30")
    two, two_moved = ids("two", "workflow", "workflow_30"), ids("two_moved", "workflow_30", "workflow_41")
    assert one == moved == two[:1]
    assert two == two_moved
    # The first line's identity is the one that loads before 2026-12-30 wrote.
    plain = lowering.sha256(lowering.canonical([ALPHA, BETA, "action", ".github/workflows/ci.yml"]))
    assert one == [f"reference:{plain.removeprefix('sha256:')}"]


def test_a_packet_whose_coverage_is_bound_to_no_tree_is_lowered(tmp_path: Path) -> None:
    """Topology leaves a key out when its value is null, so an unbound record has no ``tracked_tree_oid`` at all."""
    record = _coverage(ALPHA, prose="complete")
    for key in ("tracked_tree_oid", "tracked_object_format", "tracked_coverage_receipt_sha256"):
        del record[key]
    index = _index_with_coverage(tmp_path / "in", [record])
    out = tmp_path / "out"
    command = ["--root", str(tmp_path), "--index", str(index), "--bundle-root", str(index.parent), "--out", str(out)]
    assert lowering.main(command) == 0
    (stated,) = _jsonl(out / "manifest.jsonl")[0]["inputs"][0]["scope_coverage"]
    assert stated["tracked_tree_oid"] is None


# ── Dependencies that name only a package ────────────────────────────────────


Stated = list[tuple[str, str, str]]  # predicate, object, the file that states it


def stated_packets(root: Path, stated: dict[str, Stated]) -> list[dict[str, Any]]:
    """One packet per repository of ``synthetic-org``, holding what it states, each on a line of its own."""
    entries = []
    for name, rows in stated.items():
        repository = f"repo:synthetic-org/{name}"
        evidence = [_evidence(f"{name}{n}", path, n + 1) for n, (_, _, path) in enumerate(rows)]
        claims = [
            _claim(n, predicate, obj, repository, evidence_refs=[f"evidence:{name}{n}"])
            for n, (predicate, obj, _) in enumerate(rows)
        ]
        entries.append(
            make_bundle(
                root,
                f"synthetic-org/{name}",
                {repository: REV_A},
                [],
                claims=claims,
                evidence=evidence or [_evidence("none", "README.md")],
            )
        )
    return entries


def _named(
    root: Path, claims: Stated, publishers: dict[str, list[tuple[str, str]]]
) -> tuple[Stated, dict[str, Any], list[dict[str, Any]]]:
    """Lower alpha's ``claims`` beside ``publishers``: repository -> ``(package, manifest)``.

    Returns the dependencies as ``(from, to, file and line)``, the account, and the payloads.
    """
    published = {r: [("package.name", n, f) for n, f in names] for r, names in publishers.items()}
    payloads, account = _lower(root, stated_packets(root, {"alpha": claims} | published))
    _assert_contract(payloads)
    found = [(r["from_id"], r["to_id"], r["source_ref"].split(":", 3)[3]) for r in _rows(payloads, "depends-on")]
    return found, account, payloads


@pytest.mark.parametrize(
    ("predicate", "stated", "path", "published"),
    [
        ("package.dependency", "beta-lib", "pyproject.toml", ("beta-lib", "pyproject.toml")),
        ("package.dependency", "Beta_Lib", "node/requirements-dev.lock", ("beta.lib", "pyproject.toml")),  # PEP 503
        ("package.optional_dependency", "dev: beta-lib", "pyproject.toml", ("beta-lib", "setup.cfg")),
        ("package.group_dependency", "hosted: beta-lib", "pyproject.toml", ("beta-lib", "packages/b/pyproject.toml")),
        ("package.dependency", "@synthetic/beta", "web/package.json", ("@synthetic/beta", "package.json")),
    ],
)
def test_a_package_name_links_to_the_one_repository_that_publishes_it(
    predicate: str, stated: str, path: str, published: tuple[str, str], tmp_path: Path
) -> None:
    found, account, payloads = _named(tmp_path, [(predicate, stated, path)], {"beta": [published]})
    assert found == [(ALPHA, BETA, f"{path}:1")]
    assert account["package_names"] == {"published": 1, "read": 1, "linked": 1, "not_linked": {}}
    (reference,) = _rows(payloads, "references")
    assert (reference["reference_kind"], reference["source_path"]) == ("package", path)
    # The packet states the name; that it means this repository is concluded here, and the row says so.
    assert {r["assertion_status"] for r in _rows(payloads, "depends-on")} == {"inferred"}


@pytest.mark.parametrize(
    ("claims", "publishers", "reason"),
    [
        pytest.param(
            [("package.dependency", "beta-lib", "pyproject.toml")],
            {"beta": [("beta-lib-extra", "pyproject.toml")]},
            "published by no supplied repository",
            id="another name",
        ),
        pytest.param(
            [("package.dependency", "beta-lib", "pyproject.toml")],
            {"beta": [("beta-lib", "package.json")]},
            "published by no supplied repository",
            id="npm package of a Python name",
        ),
        pytest.param(
            [("package.dependency", "beta-lib", "package.json")],
            {"beta": [("beta_lib", "package.json")]},
            "published by no supplied repository",
            id="npm compares names as written",
        ),
        pytest.param(
            [("package.dependency", "beta-lib", "pyproject.toml")],
            {"beta": [("beta-lib", "pyproject.toml")], "gamma": [("beta_lib", "pyproject.toml")]},
            "published by more than one supplied repository",
            id="two publishers",
        ),
        pytest.param(
            [("package.dependency", "own", "pyproject.toml"), ("package.name", "own", "packages/own/pyproject.toml")],
            {"beta": [("own", "pyproject.toml")]},
            "published by the same repository",
            id="its own package",
        ),
        pytest.param(
            [("package.dependency", "beta-lib", "pyproject.toml")],
            {"beta": [("beta-lib", "tests/specimen/pyproject.toml")]},
            "published by no supplied repository",
            id="a name only a test manifest carries",
        ),
        pytest.param(
            [("package.dependency", "beta-lib", "vcpkg.json")],
            {"beta": [("beta-lib", "pyproject.toml")]},
            "not a Python or npm manifest",
            id="another ecosystem",
        ),
    ],
)
def test_a_name_that_is_not_certain_is_counted_and_not_linked(
    claims: Stated, publishers: dict[str, list[tuple[str, str]]], reason: str, tmp_path: Path
) -> None:
    found, account, payloads = _named(tmp_path, claims, publishers)
    names = account["package_names"]
    assert found == _rows(payloads, "references") == []
    assert (names["read"], names["linked"], names["not_linked"]) == (1, 0, {reason: 1})


def test_a_stated_source_decides_over_the_name(tmp_path: Path) -> None:
    def run(name: str, source: str) -> tuple[Stated, dict[str, int]]:
        claims = [
            ("package.dependency", "beta-lib", "pyproject.toml"),
            ("package.dependency", "beta_lib", "node/pyproject.toml"),
            ("package.dependency_repository", f"beta-lib -> {source}", "pyproject.toml"),
        ]
        found, account, _ = _named(tmp_path / name, claims, {"beta": [("beta-lib", "pyproject.toml")]})
        return sorted(found), account["package_names"]["not_linked"]

    once = {"the same file states its repository": 1}
    # One line of a file that states the source is the reference; the other file still has its own.
    assert run("same", "synthetic-org/beta") == (
        [(ALPHA, BETA, "node/pyproject.toml:2"), (ALPHA, BETA, "pyproject.toml:3")],
        once,
    )
    # A fork elsewhere: the same name must not point back to the repository that publishes the original.
    assert run("fork", "other-org/beta") == ([], once | {"the repository states another source for it": 1})


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("testdata/closure/node/pyproject.toml", "test data"),
        ("docs/receipts/2026/pyproject.toml", "stored receipt"),
        ("fixtures/sample/pyproject.toml", "fixture evidence"),
        ("tests/specimen/pyproject.toml", "test-only evidence"),
    ],
)
def test_test_data_and_stored_receipts_show_no_dependency_and_are_counted(
    path: str, reason: str, tmp_path: Path
) -> None:
    claims = [
        ("package.dependency", "beta-lib", path),
        ("package.dependency_repository", "beta-lib -> synthetic-org/beta", path),
    ]
    publishers = {"beta": [("beta-lib", "pyproject.toml")]}
    found, account, payloads = _named(tmp_path, claims, publishers)
    assert found == _rows(payloads, "references") == []
    assert account["package_names"]["not_linked"] == {reason: 1}
    receipt = "\n".join(lowering._claim_lines(account))
    assert f"| package.dependency_repository ({reason}) | 1 |" in receipt
    assert "left out as tests, fixtures, test data or stored receipts: 2." in receipt


def test_a_file_that_is_only_named_like_test_data_still_counts(tmp_path: Path) -> None:
    claims = [("package.dependency", "beta-lib", "packages/receipts-api/pyproject.toml")]
    found, _, _ = _named(tmp_path, claims, {"beta": [("beta-lib", "pyproject.toml")]})
    assert len(found) == 1


# The first question asked of the real graph was which repositories use one SDK. Three of nine were named, and one
# that only holds another repository's manifest as test data. These are the same forms under invented names.
_SDK = "package.dependency", "sdk", "pyproject.toml"
_SDK_SOURCE = "sdk -> synthetic-org/sdk-home"
SDK_HOME = "repo:synthetic-org/sdk-home"
SDK_PACKETS: dict[str, Stated] = {
    "sdk-home": [("package.name", "sdk", "pyproject.toml")],
    # Named before: the manifest states the repository.
    "sourced": [_SDK, ("package.dependency_repository", _SDK_SOURCE, "pyproject.toml")],
    "locked": [
        ("package.dependency_repository", _SDK_SOURCE, "node/pyproject.toml"),
        ("package.dependency", "sdk", "node/requirements.lock"),
        ("package.dependency_repository", _SDK_SOURCE, "node/requirements.lock"),
    ],
    "sourced-too": [_SDK, ("package.dependency_repository", _SDK_SOURCE, "pyproject.toml")],
    # Missed: the manifest states only the package, or its source in a form that was not read.
    "plain": [_SDK, ("package.dependency", "other", "pyproject.toml")],
    "extras": [
        ("package.optional_dependency", "dev: sdk", "pyproject.toml"),
        ("package.group_dependency", "hosted: sdk", "pyproject.toml"),
    ],
    "plain-too": [_SDK],
    "service": [_SDK],
    "grouped": [
        ("package.group_dependency", "node: sdk", "pyproject.toml"),
        ("package.group_dependency_repository", f"node: {_SDK_SOURCE}", "pyproject.toml"),
    ],
    "two-manifests": [_SDK, ("package.dependency", "sdk", "image/pyproject.toml")],
    # Named wrongly: the manifest of another repository, kept as test data. The checkout is no use of the SDK either.
    "keeps-a-copy": [
        ("package.dependency", "sdk", "testdata/closure/node/pyproject.toml"),
        ("package.dependency_repository", _SDK_SOURCE, "testdata/closure/node/pyproject.toml"),
    ],
}
SDK_USERS = {f"repo:synthetic-org/{name}" for name in SDK_PACKETS} - {SDK_HOME, "repo:synthetic-org/keeps-a-copy"}


def test_who_uses_the_sdk_names_all_nine_users_and_not_the_one_that_keeps_a_copy(tmp_path: Path) -> None:
    payloads, _ = _lower(tmp_path, stated_packets(tmp_path, SDK_PACKETS))
    _assert_contract(payloads)
    assert len(SDK_USERS) == 9
    assert {r["from_id"] for r in _rows(payloads, "depends-on") if r["to_id"] == SDK_HOME} == SDK_USERS
    assert {r["declaring_repository_id"] for r in _rows(payloads, "references")} == SDK_USERS
