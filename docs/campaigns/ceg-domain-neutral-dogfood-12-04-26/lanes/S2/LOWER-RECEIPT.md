<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, evidence, s2]
owner: engine-team
status: active
/L9_META -->

# S2 lower and materialize receipt: the CEG snapshot in the l9-org tenant

Lane S2 of [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) §S2, covering the Lower, Materialize and Snapshot identity steps. Base is `main` `fe9d86d`, which holds the S1 pack (#670) and the S2c snapshot (#669). The `engine/` diff is empty. There is no `match` call and no S3 evaluation.

## Result

| | |
|---|---|
| Content read-back | **Equal to the manifest by content.** Nodes: label, id and the digest of every stored property. Edges: type, both endpoint ids, `evidence_ref` and the digest of every stored property. 53 nodes and 56 edges. The read-back covers the whole tenant database, not only the rows written. |
| Manifest content digest | `sha256:8011275b52878748bc72934bb7287a09c760c564270630dee29bdf5e60211e52` (canonical JSON of `content` in [`manifest.jsonl`](../../../../../tests/fixtures/design_packs/l9-org/s2-snapshot/manifest.jsonl)) |
| Replay | A second sync of every batch: `created_count` 0, `replayed_count` 52 (one per edge row), and an identical read-back with no duplicate node or edge. |
| Determinism | `lower.py` run twice gives byte-identical batches. The committed `batches.jsonl` (`sha256:7a0af2e9…882e`) and `manifest.jsonl` (`sha256:9a191925…aeca`) equal its output, which the unit test checks. |
| Counts (secondary) | Repository 5, Capability 36, Finding 5, Decision 2, Intervention 4, Objective 1. PROVIDES 36, CONCERNS 6, OWNED_BY 4, ADVANCES 4, BLOCKS 2, RESOLVES 2, REQUIRES_DECISION 2. |

## Inputs

- **S1 pack:** `tests/fixtures/design_packs/l9-org/spec.yaml`, as merged (unchanged).
- **S2c extract:** [`extract/`](extract/), bound to Topology packet `sha256:b8162bac…e8d9`. The extract file hashes are carried in the manifest header.
- **Curated facts:** [`curated.yaml`](../../../../../tests/fixtures/design_packs/l9-org/s2-snapshot/curated.yaml). These come only from campaign records, and each one cites its record. The CTO confirmed the set on 2026-12-04, with one correction: S2C-F1 CONCERNS CEG, not Meta. Operator decisions D1–D6 are not lowered because they have no committed record and gate no candidate.

## Mapping (`lower.py`, lane-local decisions)

| Source | Lowered to |
|---|---|
| Repository record | `Repository {repository_id: <owner/name>, revision: git:<sha>, source_class: compiled, record_ref: s2c:repository-records#<record_sha256>}` |
| `EXPOSES` / `IMPLEMENTS` to `capability:*`, with at least one non-test evidence source | `Capability` node, plus `PROVIDES` from the owning repository (27 edges) |
| Compiled edge row | `evidence_ref` is the Topology `edge_id`. `source_ref` is `s2c:<packet semantic_hash>:<path>:<line>`. `assertion_status` is `observed`. `source_revision` is the repository revision. `confidence` comes from the Topology level: high 0.9, medium 0.6, low 0.3. |
| Curated row | Node: `source_class: curated`, `record_ref` set to the record path. Edge: `evidence_ref` is `curated:<TYPE>:<from>-><to>`, `source_ref` is `curated:<record>`, `assertion_status` is `reported`, `confidence` is 1.0. Values that no record states are omitted, so they score as missing evidence. |
| Not lowered | **No label in the pack:** package `DEPENDS_ON` 59; work-reference `SUPERSEDES` 11, `REFERENCES` 8, `BLOCKED_BY` 4, `DEPENDS_ON` 2. **Evidence only in test files (S2c F4, audit B1):** `EXPOSES` 8, `IMPLEMENTS` 2. A path counts as a test path when a directory segment is `test` or `tests`, or the file name starts with `test_`. **No equal-meaning relation (audit B2):** Topology `GOVERNED_BY` 2, where an artifact is governed by a contract; it is not the pack's `DECLARES`. All are recorded in the manifest's `not_lowered`. |

No repository→repository edge is lowered, because none exists in the compiled evidence (S2c F1). The sync order is: nodes, then edges, in the fixed order of `lower.NODE_TYPES` and `lower.EDGE_TYPES`. Each batch holds at most 500 rows; the largest has 36.

## Materialize

The test boots the engine through the D8 path, `GraphLifecycle.startup` with `init_schema_at_boot_enabled`, over a domains root that holds only `l9-org`. That runs the strict `init_schema` and then `init_dependencies`. Every batch is then sent through `handle_sync`. Neo4j is `neo4j:5.18-enterprise`, image `sha256:745cfda6713a7fa14f763d0730f464fd5b16afaccf5328ff9b4c5785c87b5f37`, through the repository's `neo4j_container` testcontainers fixture.

```bash
uv run python tests/fixtures/design_packs/l9-org/s2-snapshot/lower.py   # regenerates the fixtures
uv run pytest -m unit tests/unit/test_l9_org_s2_lower.py                 # 3 passed
uv run pytest tests/integration/test_l9_org_s2_snapshot.py               # 1 passed (real Neo4j)
```

## Findings

- **L1: `admin init_schema` cannot initialize this pack.** Its best-effort heuristic (`engine/handlers.py:3931-3945`: required and the name contains `id`) creates UNIQUE on `Decision.decided` and on `Intervention.objective_id`. Sync then fails with `ConstraintValidationFailed` for the two undecided decisions; this was reproduced. The D8 boot path (declared `idproperty` only, default on) is correct, so S2 uses it. This is a generic-repair candidate, reported to the CTO, with no engine change here.
- **L2: `ADVANCES` taxonomy edges carry no properties.** The interventions endpoint's `taxonomyedges` writes `ADVANCES` with no `evidence_ref`, `source_ref` or `_tenant`. Its provenance exists only on the Intervention node (`objective_id`, `record_ref`). The manifest models these edges as empty-property edges, and the read-back checks them.
- **L3:** 96 of the 123 compiled edges are not lowered (see Mapping), so the graph holds only part of the packet's repository facts. The 27 lowered edges are the non-test `EXPOSES` and `IMPLEMENTS` edges, the only compiled relations the pack can hold with the same meaning. The audit (B1, B2; [AUDIT.md](AUDIT.md)) removed 10 test-fixture edges and the 2 `GOVERNED_BY` edges that had been relabelled as `DECLARES`, so no `Contract` node is materialized.
- **L4: CEG's contract-declared dependencies cannot be expressed in the S1 ontology.** The pack has no Repository→Repository edge. Its `DEPENDS_ON` is Capability→Capability, and expressing a dependency through another type or an invented capability is not allowed. None is lowered, and each is recorded here:
  - **CEG → Constellation.Gate.** Gate routes CEG's six actions and holds the caller policy: `engine/spec.yaml:51-57`, `docs/contracts/auth/rbac-policy.yaml:148`.
  - **CEG → Enrichment.Inference.Engine.** The ENRICH feedback loops are EIE's, and Gate owns `enrich` for EIE: `docs/contracts/FEEDBACK_LOOPS.md:26`, `docs/contracts/HANDLER_PAYLOADS.md:404`.
  - **CEG → Quantum-L9/Gate_SDK** (`constellation-node-sdk`, TransportPacket): `pyproject.toml:84`, `AGENTS.md:126`. This one is outside the campaign set, so it is a citation only, never a node.
  - **Topology and Meta:** no CEG file outside the campaign folder declares either one as a dependency.
- **L5: whether DQ-3 is decided is contested across the records, and W1 depends on it (audit B3).**
  - **The lowered reading, `decided: false`:** CENSUS §A gives M2-L9 / DQ-3 as open. M2B-CLOSE:41 and VERIFY PREREG F8 agree. This is the reading the CTO confirmed.
  - **The conflicting record:** PR #666, `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L9/SPEC.md:13-15` at head `5e28697`, says withdrawal contract v1 (the DQ-3 wire form) "is admitted on both sides": the CEG CTO accepted it, and "the EIE operator ruled EIE D19 = A on 2026-12-04 at about 23:00 EST".
  - **Why the lowered reading stands:** PR #666 is open and unmerged, and no `D19` record exists in EIE at the S2c-pinned `856901f`.
  - **Effect:** If D19 = A is committed, DQ-3's node fact changes. That is exactly the W1 change, and it needs a new snapshot. S3 and the verifier must treat DQ-3's state as contested until then.

Option A semantics apply: this snapshot claims no currentness, completeness or retirement. Curated facts are not compiled facts and are marked as curated.
