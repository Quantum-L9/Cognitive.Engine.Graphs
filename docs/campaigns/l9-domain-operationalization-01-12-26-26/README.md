<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-operationalization-01]
owner: engine-team
status: active
/L9_META -->

# L9-DOMAIN-OPERATIONALIZATION-01

## Authority

Operator mission of 2026-12-26: commission L9, the Quantum-L9 engineering organization, as a second
operational CEG domain beside PlasticOS.

This is a new mission. It does not reopen or rescore CEG-DOMAIN-NEUTRAL-DOGFOOD
([`../ceg-domain-neutral-dogfood-12-04-26/`](../ceg-domain-neutral-dogfood-12-04-26/)). That
campaign's result ("no demonstrated leverage", S4 and S4-R) stands. Its packs
`tests/fixtures/design_packs/l9-org` and `l9-org-r` and its records are unchanged.

Staging has served the domain from live data since 2026-12-30:
[`STAGING-QUALIFICATION.md`](STAGING-QUALIFICATION.md).

## Slice 1: accepted Topology Packets to `l9-ops` sync batches

| Piece | File |
|---|---|
| Design pack `l9-ops`, `0.3.0-proposed` in slice 1, now `0.5.0-proposed` | [`tests/fixtures/design_packs/l9-ops/spec.yaml`](../../../tests/fixtures/design_packs/l9-ops/spec.yaml) |
| Lowering tool | [`tools/lower_topology_packets.py`](../../../tools/lower_topology_packets.py) |
| Unit tests (synthetic bundles and runs) | [`tests/unit/test_lower_topology_packets.py`](../../../tests/unit/test_lower_topology_packets.py) |
| Integration test (Neo4j Enterprise testcontainer) | [`tests/integration/test_l9_ops_topology_sync.py`](../../../tests/integration/test_l9_ops_topology_sync.py) |
| Real run: counts and digests | [`REAL-RUNS.md`](REAL-RUNS.md) |

The domain id is `l9-ops`. `l9` is not a legal tenant id: the grammar needs 3 to 63 characters
(`engine/utils/security.py` `tenant_id_defect`).

The pack holds Repository and Capability nodes, `PROVIDES` and repository-to-repository `DEPENDS_ON`.
It carries over no Intervention, Objective, Finding, Decision or Contract from `l9-org-r`: no
published source supplies them. `engine/` and `chassis/` are unchanged.

## Receipt summary

Source: the 13 units published by `Quantum-L9/l9-meta-injector` run 51874236416 at
2026-12-26T00:58:23Z, fetched with `Cursor-Governance/ops/scripts/topology_query.py` (each bundle
checked against the manifest digest its publication recorded). Every packet is `l9.topology` 1.2.0
with validation `passed`. The files of the run are not in this public repository; their digests are in
[`REAL-RUNS.md`](REAL-RUNS.md).

| Lowered | Count |
|---|---|
| Repository | 14 |
| Capability | 57 |
| `PROVIDES` | 57 |
| `DEPENDS_ON` (repository to repository) | 5 |

- Edges read: 42,511. Lowered: 62. Not lowered: 42,449, counted by kind in the receipt.
  - 38,068 are `CONTAINS` (repository to its own artifacts).
  - 14 capability edges have test files as their only evidence, so 14 capability records get no row.
  - 1 `REFERENCES` edge to a repository is not a dependency and is not lowered.
- All 5 `DEPENDS_ON` rows are between `l9-constellation-topology` and `l9-meta-injector`. No other
  published packet carries a dependency edge whose target is a repository.
- Stored content digest: `sha256:848b96b0c68ac219730b8be3a3c6064276ca2be50a45fe2d34b28332711d13d5`.
- Withdrawals emitted: 0.

## What slice 1 proves

- The published packets lower to `l9-ops` batches deterministically: the same bundles and
  publication give byte-identical files.
- Every edge row passes the generator's own row admission (`normalize_relationship_rows`) and carries
  `evidence_ref`, `source_ref`, `source_revision`, `confidence`, `assertion_status` and `polarity`.
- On a Neo4j Enterprise testcontainer the batches materialize through `handle_sync`, read back equal
  to the manifest by content, and a replay creates nothing.
- The PlasticOS tenant served beside it holds no node afterwards and refuses every `l9-ops` batch.
- `match` in direction `capability_providers` returns exactly the repositories that provide a
  capability of the queried kind.

## What slice 1 does not prove

- Nothing was sent to a deployed CEG. No Gate transport, domain admission, pack publication or
  deployment was exercised. The pack is a proposed design pack under `tests/fixtures/`.
- No synchronization runs on a schedule. The tool was run once, by hand, over one publication.
- No decision used the graph, and the two scoring dimensions are counts with proposed weights, not
  a validated ranking.
- Observation time is on nodes only. The relationship row contract has no field for it, so an edge's
  publication is found through the packet id in its `evidence_ref` and the manifest.
- Retirement is not handled. `evidence_ref` names the packet, so each new revision of a repository
  adds new edges and the edges of the earlier revision stay. Removing them needs the
  relationship-evidence withdrawal contract (`RELATIONSHIP_WITHDRAWAL_ENABLED`, default off), which
  this slice does not use.
- A repository that is named as a dependency target but has no published packet gets no node and
  no edge. It is counted as not lowered.

## Strategic Plan projection (pack `0.4.0-proposed`)

Added for STRATEGIC-PLANNER-ACTIVATION-01. The pack gains a read model of one admitted Strategic Plan
revision: `StrategicPlanRevision`, `StrategicNode` and the Plan's relations, with `RELIES_ON` as the only
edge from a Plan node to an observed Repository. `engine/` and `chassis/` are unchanged.

- **L9 Memory is the Plan's only store.** The sender is Cursor-Governance `ops/autonomy/planner_ceg.py`,
  which sends only a revision it verified as admitted. Nothing here admits or changes a Plan, and the
  projection can be sent again from Memory at any time.
- **Revisions never overwrite each other.** A node id is `<revision ref>#<node ref>`.
- **Intent, hypothesis and observation stay apart.** `epistemic_class` separates intent from
  hypothesis, and every Plan relation is `reported`. Only Topology rows are `observed`.
- **An unknown repository is refused, not created.** The published Topology snapshot of slice 1 holds 14
  repositories, so a `RELIES_ON` row to any other is refused until its packet is published and synced.
- `match` in direction `strategic_frontier` returns the nodes of the named revision with three counts:
  how many Plan nodes rest on it, how many capabilities its repositories provide, and how many other
  nodes share its repositories. The weights are proposed, not a validated ranking.

Proven by [`tests/integration/test_l9_ops_strategic_projection.py`](../../../tests/integration/test_l9_ops_strategic_projection.py)
on a Neo4j Enterprise testcontainer with a synthetic Plan. Nothing was sent to a deployed CEG. A Plan
is private, so no real Plan content is committed here.

## Value provenance on Repository (pack `0.5.0-proposed`)

The pack declares `revision_provenance` and `packet_id_provenance` on `Repository`, each
`enum [observed, enriched]`, the shape `engine/sync/row_contract.py` ("value provenance") and the
PlasticOS pack use. `revision` and `packet_id` are now provenance-governed. Nothing else moved: no new
value property, endpoint, direction, StrategicPlanRevision or StrategicNode term. `engine/` and
`chassis/` are unchanged.

- **What it enables.** A peer cartridge may declare the same two companions and stay compatible under
  `eie-ceg-sync/v2`. Its `revision` and `packet_id` then sync in full mode, where an observed value is
  eligible to be sent, labelled `observed`, with no enrichment step. Before, a cartridge declaring
  them was refused ("sent by EIE, not declared by CEG"), so both fields stayed in legacy mode.
- **What stays the same.** The lowering tool sends no companion. The slice-1 batches pass
  the row contract unchanged, and the generated sync Cypher under default flags is byte-identical
  (the `l9-ops` digest in `tests/unit/test_extension_capture.py` did not move).
- **Not expressible.** The cartridge's four aggregates (`provided_capability_count`,
  `provided_capability_kinds`, `repository_dependency_count`, `repository_dependent_count`) and its
  two computed booleans are not Repository properties here. This graph holds them as `PROVIDES` and
  `DEPENDS_ON` edges and scores them as counts, so they get no property and no companion.
  `publication_run_id`, `observed_at`, `source_class` and `record_ref` describe the row, not a value
  a peer observes, and get none either.
- **Not decided here.** Two writers would now reach `revision` and `packet_id`: the lowering tool
  (unlabelled) and a peer (labelled). With `SYNC_PROVENANCE_PRECEDENCE_ENABLED` on, an unlabelled
  value counts as enriched and does not replace a stored observed one, so a later lowering run
  would not refresh a revision a peer wrote as observed. With the flag off (the default) the last
  write wins. Which writer owns the two fields, and whether the peer sets `syncobserved: false` for
  them, is the cartridge owner's choice. The Repository endpoint declares no `line_provenance` and
  no `sync_version`, so the two-writer row contract does not apply to it.

Proven by [`tests/unit/test_l9_ops_value_provenance.py`](../../../tests/unit/test_l9_ops_value_provenance.py).
Nothing was sent to a deployed CEG, and no cartridge was changed.

## Slice 3: a measured refresh from the second real publication

Slice 1 is the publication of 2026-12-26T00:58:23Z. Slice 3 is Meta run 52017396168, published
2026-12-26T22:21:28Z, lowered by the same tool ([`REAL-RUNS.md`](REAL-RUNS.md)). `engine/` and `chassis/` are unchanged.

| Between the two runs | Count |
|---|---|
| Units moved / reused unchanged | 5 / 8 (6 repositories moved: one unit describes two) |
| Repository, Capability nodes: added / only in the earlier run | 0 / 0 (14 and 57 in both) |
| `PROVIDES` facts in both; evidence rows unchanged / superseded and replaced | 57; 20 / 37 |
| `DEPENDS_ON` facts in both; evidence rows unchanged / superseded and replaced | 2; 0 / 5 |

A fact is `(type, from, to)`. No fact was present only in the earlier run. If one were, that would not
retire it: a packet says what it observed and carries no retirement statement. `DEPENDS_ON` edge ids are
not a stable identity either. Two of the five changed only because the pinned workflow revision did.

Measured on a Neo4j Enterprise testcontainer, slice 1 then slice 3, default flags:

- **Nodes are updated in place.** 14 repositories and 57 capabilities, all equal to the slice-3 manifest.
- **Edges accumulate.** 62 become 104. 37 of 57 `PROVIDES` facts hold two edges. The two `DEPENDS_ON`
  facts go from 2 and 3 edges to 4 and 6. Each later revision adds a set.
- **`match` does not move.** Every score, dimension and rank in `capability_providers` is unchanged for all
  three capability kinds, with no duplicate row. Both dimensions count distinct ids, not edges.
- **Citations do go stale.** With the two evidence-citation flags on, 20 of 56 cited references name a
  superseded packet. The limit of 10 per dimension lets them displace current ones.

The existing withdrawal contract repairs this with no engine change. `--previous DIR
--withdraw-superseded` (off by default) emits one withdrawal row per superseded evidence row of a fact the
newer packet states again, and none for a fact it does not state. With `RELATIONSHIP_WITHDRAWAL_ENABLED`
and `WITHDRAWN_EDGES_EXCLUDED_ENABLED` on, after the 42 rows:

- each `PROVIDES` fact has one live edge, and `DEPENDS_ON` has the newer packet's own five;
- all 104 edges are still stored, `match` answers as before, and no citation is stale (46 of 46 current);
- replaying the withdrawals or slice 3 changes nothing.

Limits:

- The reason sent is `source_invalidated`, the nearest in the contract's closed list.
- The pack's two scoring expressions are `customcypher`, which the exclusion flag does not filter
  ([`docs/FEATURE_GATES.md`](../../FEATURE_GATES.md)). Withdrawing superseded evidence is safe, but a fact
  whose every edge is withdrawn would still be counted in the score until the pack tests `_withdrawn`.
- The lowered assertions carry no `evidence_version`, so a batch that states a withdrawn edge again is
  refused whole. A late replay therefore cannot revive it, and neither can a real return to an earlier
  packet.
- Both flags are per process, so they also change PlasticOS. Nothing was sent to a deployed CEG.

## Currentness (pack `0.10.0-proposed`)

A fact in the graph is `confirmed`, `unconfirmed` or `retired`, and an answer says which beside the score. An
omission retires a fact only when a newer packet is a complete and comparable reading of the source that stated it,
by Topology's rule (ADR-0041, ADR-0078) and per extractor family. Everything else that a packet does not state is
unconfirmed.

- **Contract for readers, decisions and evidence:** [`lanes/CEG-PACK-CURRENTNESS.md`](lanes/CEG-PACK-CURRENTNESS.md).
- **For the approver:** [`PACK-REVIEW-0.10.0.md`](PACK-REVIEW-0.10.0.md). 0.9.0 was sent back and must not be approved.
- **Lowering:** `--reconcile`, with the previous run's output as `--previous`, writes the batches in sending order,
  `withdrawals.jsonl`, `accepted.jsonl` (what the next run needs) and `reconciliation.jsonl` (each outcome and the
  observation it rests on). Send the batches in order, then the withdrawals in order.
- **Slice 3's limits, now:** the lowered assertions carry `evidence_version` in this mode, so a real return to an
  earlier packet is confirmed again, and every pack expression over observed edges skips a withdrawn one.
- Published packets carry no coverage yet, so nothing real can be retired today.

## Reproduce

```bash
python3 <Cursor-Governance>/ops/scripts/topology_query.py status        # the published units
python3 <Cursor-Governance>/ops/scripts/topology_query.py bundle <unit>  # fetch and verify one bundle
# RUN is a directory outside every public repository; topology_ceg.py index writes INDEX.jsonl there.
python tools/lower_topology_packets.py --root "$RUN" --index "$RUN/INDEX.jsonl" --bundle-root ~/.l9/topology/packets --out "$RUN/now"
pytest tests/unit/test_lower_topology_packets.py
pytest tests/integration/test_l9_ops_topology_sync.py   # Neo4j Enterprise testcontainer
pytest tests/integration/test_l9_ops_strategic_projection.py   # same, synthetic Plan
```

Neither the bundles nor what is lowered from them belongs in this public repository: both name files of
private ones. [`REAL-RUNS.md`](REAL-RUNS.md) has the counts and digests.

## Open operator decisions

Recorded 2026-12-26 from the Phase 0 reconciliation. Item 1 is decided, item 2 in part; the rest are open.

1. **Current-state fact ownership. Decided 2026-12-30 (Founder):** CEG-DN-D1 Option C with Option B's
   fact-class split. CEG owns the operational graph and the lifecycle of current-state facts; Memory
   owns knowledge, decisions and lessons. The table, and what a class must prove before CEG realizes it, are
   in [DECISION-WORLD-MODEL-OWNERSHIP.md](../ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md#0-decision).
   A first sync does not wait for it.
2. **Admitting the `l9-ops` tenant in a deployed CEG.** Needs a named human pack reviewer, a
   `TENANT_ALLOWLIST` and database-list change in `.l9/deployment.yaml`, a pack-declaration tool
   that can declare more than one pack, and a release. Staging first.
   **Decided 2026-12-26 (Founder):** "l9-ops is approved for staging then production". The ruling
   names no pack digest: the exact reviewed pack bytes and each release still need the Founder's
   approval.
   Found afterwards, 2026-12-26: staging cannot carry this feed. Gate's static registry routes CEG traffic to
   the production container's address, and staging and production read one pack folder (`.l9/deployment.yaml`),
   so staging proves only that CEG starts and stays healthy. The contract's backup, verify and restore-test
   commands name `neo4j` and `plasticos` only: the `l9-ops` database is not backed up yet.
3. **Node-wide switches.** The match-intelligence flags in CEG and `CONVERGE_GRAPH_SYNC_ENABLED` in
   EIE are per process, so enabling them for L9 also changes PlasticOS.
4. **Neo4j Enterprise in production.** Relationship rows (`PROVIDES`, `DEPENDS_ON`) need it.
   The `.l9/deployment.yaml` at tag `v2.6.1`, the deployed release, pins `neo4j:5.15-enterprise` by digest,
   which meets the 5.7+ requirement (checked 2026-12-26). That is what the release's contract declares; the
   running server was not queried. It replaces the 2026-12-17 record of "not available".
5. **Relationship withdrawal** (`RELATIONSHIP_WITHDRAWAL_ENABLED`, default off). Without it each new
   packet revision adds edges and the earlier revision's edges remain. Measured in slice 3: one refresh took
   62 edges to 104, `match` results did not change, and evidence citations went stale. Turning on this flag and
   `WITHDRAWN_EDGES_EXCLUDED_ENABLED`, and sending the superseded rows, restores the current edges as the only
   live ones.
