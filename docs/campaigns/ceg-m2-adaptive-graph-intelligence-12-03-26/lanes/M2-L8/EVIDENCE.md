<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2b-evidence-integrity, evidence, m2-l8, gds, tenant-isolation, p-12]
owner: engine-team
status: active
/L9_META -->

# M2-L8 — evidence (GDS tenant isolation, evidence-state filtering, P-12)

Spec: [SPEC.md](SPEC.md). Flags: `docs/FEATURE_GATES.md`, "GDS tenant-scoped
projection and evidence filter (M2-L8)".

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `90a4ba5c` |
| Neo4j / GDS | `neo4j:5.18-enterprise` (Neo4j Kernel 5.18.1 enterprise) with bundled Graph Data Science **2.6.2** (`RETURN gds.version()`). This is the image the session testcontainer and CI's deep plan use. |
| Driver / Python | `neo4j` driver 5.28.8; Python 3.12.13 |
| GDS API | Cypher aggregation projection `gds.graph.project(graphName, sourceNode, targetNode, dataConfig, configuration)`, as documented in the GDS 2.6 manual, "Projecting graphs using Cypher". A null `targetNode` from an `OPTIONAL MATCH` projects the source as an unconnected node. `sourceNodeLabels` / `targetNodeLabels` take a list. Context7 was not available on this surface, so this was checked against the official docs (2.6 page and current page). Also used: `gds.louvain.mutate` (`consecutiveIds`), `gds.graph.nodeProperty.stream`, `gds.util.asNode`, all available in 2.6.2. |
| Tests first | L8-1 and L8-5 (`tests/integration/m2_gds/test_tenant_isolation.py`) were committed at `b3c41af`, before any engine change. |

## L8-1: communities do not cross tenants

The graph is one database with three tenants. Tenant `a` has a1, and a2–a3, which
transact. Tenant `b` has b1, and b2–b3, which transact. There is a cross-tenant
relationship a1 → b1. Tenant `c` (c1–c2) is not on the allowlist `{a, b}`.

**On main** (`90a4ba5c`): the test body was run with the flag line removed, because
the flag does not exist on main. It fails as the spec predicts:

```
E   AssertionError: community 3 crosses tenants: ['a1', 'b1']
```

The flag-off characterization `test_flag_off_keeps_database_wide_projection` passes.
It shows that on main a1 and b1 share a community and tenant `c` is written.

**With `gds_tenant_scoped_projection_enabled`:**
`test_louvain_communities_do_not_cross_tenants` passes. Every community holds one
tenant. a2/a3 and b2/b3 are joined. The cross-tenant edge joins nothing. Tenant `c`
is never written (`cluster` stays null). No `facility_communities*` projection
remains.

## L8-2: expired relationships

Test: `tests/integration/m2_gds/test_evidence_filter.py`. One tenant has three
relationships: x1 → x2 with `expires_at` in the past, y1 → y2 with it in the
future, and z1 → z2 with none.

- **Flag on, database-wide projection:** the projection holds 6 nodes and 2
  relationships. x1 and x2 are not joined; y1/y2 and z1/z2 are.
- **Flag on, tenant-scoped projection:** same result.
- **Flag off (characterization):** the expired relationship is projected, and x1
  and x2 share a community.

## L8-3: P-12 measurement (EIE G3 / UP-9, pack R13)

Test: `tests/integration/m2_gds/test_communitymatch_measurement.py`, which asserts
every cell below.

**Graph.** One tenant. t1..t4 transact pairwise (community A), u1..u4 likewise
(community B), and e1 has no relationship.

**Score.** The `communitymatch` expression compiled by `engine/scoring/assembler.py`,
with the shipped defaults: binary match and undeclared `bias`. It is evaluated in
Cypher on the stored node. Values are the expression before the dimension clamp:
1.5 is clamped to 1.0 in the score.

**Columns.** The query `community_id`: absent, community A, community B.

| State | Candidate | Q absent | Q = A | Q = B |
|---|---|---|---|---|
| before Louvain | transacting (t1) | 0.5 | 0.5 | 0.5 |
| before Louvain | edgeless (e1) | 0.5 | 0.5 | 0.5 |
| after Louvain | transacting (t1) | 0.5 | 1.5 | 0.2 |
| after Louvain | edgeless (e1) | 0.5 | **0.2** | **0.2** |
| after Louvain, `communitymatch_singleton_as_unknown_enabled` | transacting (t1) | 0.5 | 1.5 | 0.2 |
| after Louvain, `communitymatch_singleton_as_unknown_enabled` | edgeless (e1) | 0.5 | **0.5** | **0.5** |

The table is identical under the native projection (main) and under
`gds_tenant_scoped_projection_enabled`. After Louvain, e1 is a one-member community
distinct from A and B.

**Verdict: the 0.2 regression reproduces.** Before Louvain, an edgeless facility
scores 0.5 (unknown) against any query community. After Louvain it scores 0.2 (a
mismatch), the same as a transacting facility that really sits in another community.
`communitymatch_singleton_as_unknown_enabled` is therefore implemented: with it on,
the edgeless facility returns to 0.5, and the transacting facility's real match
(1.5) and real mismatch (0.2) are unchanged. Off, the expression is main's, byte for
byte. Whether to turn it on, and whether TRANSACTED_WITH should drive communities,
is pack policy and is not decided here.

**Reproduce** (needs Docker):

```bash
docker run -d --name ceg-neo4j -p 7687:7687 -e NEO4J_ACCEPT_LICENSE_AGREEMENT=yes \
  -e NEO4J_AUTH=neo4j/l9-test-password -e 'NEO4J_PLUGINS=["graph-data-science"]' neo4j:5.18-enterprise
NEO4J_TEST_URI=bolt://localhost:7687 NEO4J_TEST_PASSWORD=l9-test-password CEG_REQUIRE_INTEGRATION=1 \
  .venv/bin/python -m pytest -s tests/integration/m2_gds/test_communitymatch_measurement.py
```

`-s` prints the rows above once per projection mode. Without `NEO4J_TEST_URI`, the
session testcontainer (`tests/conftest.py`) starts the same image.

## L8-4: all flags off is main

- **Statements:**
  `tests/unit/test_m2_gds_tenant_projection.py::test_all_flags_off_sends_mains_louvain_statements_byte_for_byte`
  records the four Louvain statements and compares them, with their parameters and
  database, to main's text. Its golden strings were checked by running the same test
  against `origin/main`'s `engine/gds/scheduler.py`: it passes there too.
- **communitymatch expression:**
  `test_singleton_flag_off_compiles_mains_communitymatch` checks main's expression.
- **Defaults:** `test_flags_default_off` checks all three defaults.
- **Existing suites:** these ran unchanged, 647 tests, all passing (integration
  ones on the real Neo4j + GDS above):
  - Unit: `tests/unit/test_gds_scheduler.py` (47), `test_gds_dependency_barrier.py`
    (22), `test_gds_node_similarity.py` (34), `test_gds_cron.py` (49),
    `test_gds_staleness.py` (19), `test_gds_health_integrity.py` (13),
    `test_gds_health_wiring.py` (7), `test_gds_health_consumers.py` (2),
    `test_gds_scheduler_registry.py` (8), `test_hgkr_gds_dag.py` (19),
    `test_hgkr_pass2.py` (59), `test_communitymatch_membership.py` (11),
    `test_dimension_knownness.py` (19), `test_scoring.py` (20),
    `test_scoring_assembler.py` (6), `test_scoring_admission_default_off.py` (2),
    `test_scoring_bounds_and_null_strategy.py` (33),
    `test_scoring_compiler_defaults.py` (71), `test_scoring_dimension_metadata.py`
    (13), `test_scoring_security.py` (28), `test_scoring_spec_strict_validation.py`
    (116), `test_scoring_weights.py` (24).
  - Integration: `tests/integration/test_gds_native_effects.py` (16),
    `test_gds_node_similarity.py` (4), `test_gds_cooccurrence_prune.py` (2),
    `test_gds_temporal_recency.py` (2), `test_community_membership.py` (1).

## L8-5: undeterminable tenant set

- **Integration:** `test_unattributed_node_means_no_write_and_a_logged_reason`
  adds one `Facility` without `_tenant`. The job reports `failed` with
  `tenant set undeterminable for job facility_communities: 1 projected node(s) carry
  no string _tenant; nothing written`. No node gets `cluster` and no projection is
  left. The log line names counts only, never the node.
- **Unit:** `test_undeterminable_tenant_set_writes_nothing` covers a failed tenant
  read and unattributed nodes. In both cases the tenant read is the only statement
  sent.

## L8-6

- All three flags are documented in `docs/FEATURE_GATES.md`; no existing default
  changed.
- Nothing is skipped, xfailed or weakened.
- `make validate` and `make check`: see the PR body.

## Decisions (lane-local)

1. **Tenant source.** The tenants are the distinct `_tenant` values of the job's
   projected nodes, narrowed to `EngineState.tenant_allowlist` when one is set. With
   no allowlist, every tenant present runs.
2. **Unattributed nodes fail closed.** A projected node without a string `_tenant`
   belongs to no tenant's projection. Writing the others would silently change its
   neighbours' communities, so the whole job writes nothing.
3. **Community ids are disjoint across tenants.** Per-tenant `gds.louvain.write`
   would restart ids at each projection, so two tenants would share community ids,
   and a `communitymatch` reading across tenants would score them as a match.
   Instead, each tenant is mutated with `consecutiveIds: true` and written into its
   own id range, through a statement that sets only nodes of `$tenant`. The range
   base is `slot × 2^31`, where `slot` is in [1, 2^31 − 1] and comes from the
   SHA-256 of the tenant id. Ids remain labels per run, as before.
   - **Fixed after review (Codex on #665).** The first revision offset each tenant by
     the community counts of the tenants written before it. If a tenant failed on a
     later run, it kept its old ids while another tenant was rewritten into the same
     ids. Ranges keyed on the tenant id alone close that.
   - **Edge cases.** If two present tenants fall into the same range, the job fails
     closed. A tenant with 2^31 or more communities is refused.
   - **Stability runs.** In the same review, `_run_stable_louvain` was found to
     average a tenant-scoped `failed` or `partial` run as a success. It now drops
     `failed` runs, reports `partial`, and returns `skipped` unchanged. The native
     path reports no status, so its behaviour is unchanged.
4. **Partial failure.** A failing tenant leaves the tenants already written in
   place. The job reports `partial`; if every tenant fails, it reports `failed`.
5. **Evidence filter without tenant scope.** With only
   `gds_projection_evidence_filter_enabled` on, one database-wide Cypher projection
   is followed by main's `gds.louvain.write`.
6. **nodeSimilarity is not changed.** Its projection is its own code
   (`engine/gds/node_similarity.py`), outside this lane's write paths. The spec
   scopes it in only "if it shares the projection code", and it does not.
7. **Singleton count.** Members are counted over the domain's declared candidate
   labels (`matchentities.candidate`), using one label expression `(peer:A|B)`, and
   only within the candidate's own tenant: `peer._tenant = candidate._tenant`. A
   domain with no candidate label gets no predicate.
   - **CTO REMEDIATE 665, item 1.** The first revision counted peers across the
     whole database. Any id two tenants share, for example ids a native (flag-off)
     run wrote, then let another tenant's members make a singleton look populated.
   - **Where the tenant comes from.** The tenant is read from the candidate node,
     not passed as a `$param`. The match query carries no tenant parameter, and
     adding one means editing `engine/handlers.py`, outside this lane's write paths.
   - **A candidate without `_tenant`** counts no peer and keeps the legacy branches.
   - **Witness:** `tests/integration/m2_gds/test_singleton_tenant_scope.py`. Tenants
     `a` and `b` share community id 7 and a1 is `a`'s only member. a1 scores 0.5
     with the flag on, where the cross-tenant count of `b43eacd6` scored it 0.2.
8. **L8-1 witness for a connected tenant (CTO REMEDIATE 665, item 2).**
   `test_a_connected_non_allowlisted_tenant_is_never_written` has allowlist {a} and
   edges a1 → c1 → a2. It asserts c1 is unwritten and exactly a's two nodes are
   written. I removed the projection's target `_tenant` filter and the write's
   `_tenant` guard locally, and the test then fails.

## Residual risk and open items

- **Production GDS version: UNKNOWN.** `docker-compose.prod.yml` pins
  `neo4j:5.15-enterprise`, whose bundled GDS version was not checked here. The
  aggregation projection is documented in the GDS 2.6 manual and verified on
  2.6.2. Confirm the deployed version before turning the tenant flag on.
- **nodeSimilarity can still cross tenants.** It is unchanged (decision 6). Scoping
  it needs a lane with `engine/gds/node_similarity.py` in its write paths.
- **Singleton knownness.** With the singleton flag on, the `<dim>__known` knownness
  projection still reports a singleton's community as known (not null). Knownness is
  outside `communitymatch` and outside this lane's write scope.
- **Write size.** Each tenant's community write is one statement and is bounded by
  `neo4j_query_timeout_s`. A tenant too large for that fails, and the job reports
  `partial` or `failed`, with no silent loss.
- **Cost of the singleton count.** The count runs once per scored candidate. It can
  use an index on the candidate label's community property where one exists.
