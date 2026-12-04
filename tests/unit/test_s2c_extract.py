"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, campaign, ceg-domain-neutral-dogfood, s2c]
owner: engine-team
status: active
--- /L9_META ---

S2c extract (docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2/extract.py)
tested on a synthetic minimal Topology Packet bundle.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "s2c_extract", ROOT / "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S2/extract.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
extract = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(extract)

CEG = "repo:Quantum-L9/Cognitive.Engine.Graphs"
OUTSIDER = "repo:Example/Outside"


def _edge(eid: str, etype: str, src: str, dst: str) -> dict:
    return {"edge_id": eid, "edge_type": etype, "source_id": src, "target_id": dst, "evidence_refs": ["evidence:1"]}


def _bundle(tmp: Path, subjects: tuple[str, ...]) -> Path:
    repos = [{"repository_id": r, "artifact_ids": [f"artifact:{i}"], "name": r} for i, r in enumerate(subjects)]
    repos.append({"repository_id": OUTSIDER, "artifact_ids": ["artifact:x"], "name": "outside"})
    artifacts = [{"artifact_id": a, "repository_id": r["repository_id"]} for r in repos for a in r["artifact_ids"]]
    edges = [
        _edge("edge:c0", "CONTAINS", CEG, "artifact:0"),
        _edge("edge:d0", "DEPENDS_ON", CEG, "package:neo4j"),
        _edge("edge:e0", "EXPOSES", "artifact:0", "capability:http-route:1"),
        _edge("edge:o0", "DEPENDS_ON", OUTSIDER, "package:neo4j"),
    ]
    evidence = [{"evidence_id": "evidence:1", "source_ref": {"source_path": "pyproject.toml", "line_number": 3}}]
    (tmp / "payload").mkdir(parents=True)
    for name, rows in {
        "repository-records": repos,
        "edge-records": edges,
        "artifact-records": artifacts,
        "evidence": evidence,
    }.items():
        (tmp / "payload" / f"{name}.json").write_text(json.dumps(rows))
    (tmp / "manifest.json").write_text(json.dumps({"packet_type": "l9.topology", "packet_version": "1.1.0"}))
    (tmp / "packet.json").write_text(json.dumps({"packet_id": "packet:t", "semantic_hash": "sha256:t"}))
    return tmp


def _rows(path: Path) -> list[dict]:
    lines = path.read_text().splitlines()
    assert "_l9_meta" in json.loads(lines[0])
    return [json.loads(line) for line in lines[1:]]


def test_filters_subjects_summarizes_contains_and_digests_records(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path / "b", extract.SUBJECTS)
    assert extract.main(["extract.py", str(bundle), str(tmp_path / "o")]) == 0
    repos = _rows(tmp_path / "o/repository-records.jsonl")
    edges = _rows(tmp_path / "o/edge-records.jsonl")
    assert [r["repository_id"] for r in repos] == sorted(extract.SUBJECTS)
    assert [e["edge_id"] for e in edges] == ["edge:d0", "edge:e0"]  # outsider dropped, CONTAINS summarized
    assert edges[1]["source_repository_id"] == CEG
    assert edges[0]["evidence_sources"] == [{"source_path": "pyproject.toml", "line_number": 3}]
    contains = {c["repository_id"]: c["count"] for c in _rows(tmp_path / "o/contains-summary.jsonl")}
    assert contains[CEG] == 1
    assert sum(contains.values()) == 1
    source = {e["edge_id"]: e for e in json.loads((bundle / "payload/edge-records.json").read_text())}
    assert edges[0]["record_sha256"] == extract.sha256(extract.canonical(source["edge:d0"]))
    repo_src = json.loads((bundle / "payload/repository-records.json").read_text())[0]
    ceg = next(r for r in repos if r["repository_id"] == repo_src["repository_id"])
    assert ceg["record_sha256"] == extract.sha256(extract.canonical(repo_src))


def test_output_is_deterministic_across_runs(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path / "b", extract.SUBJECTS)
    for out in ("o1", "o2"):
        assert extract.main(["extract.py", str(bundle), str(tmp_path / out)]) == 0
    for name in ("MANIFEST", "repository-records", "edge-records", "contains-summary"):
        assert (tmp_path / f"o1/{name}.jsonl").read_bytes() == (tmp_path / f"o2/{name}.jsonl").read_bytes()


def test_missing_subject_is_rejected(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path / "b", extract.SUBJECTS[:-1])
    assert extract.main(["extract.py", str(bundle), str(tmp_path / "o")]) == 3
