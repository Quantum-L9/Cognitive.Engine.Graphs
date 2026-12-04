<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2b-evidence-integrity, lane-spec, m2-l8, gds, tenant-isolation]
owner: engine-team
status: active
/L9_META -->

# M2-L8 — GDS tenant isolation and evidence-state filtering (CEG-M2B-EVIDENCE-INTEGRITY)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-04, operator
instruction "Start and keep the work going overnight together with EIE" (follow-on to
CEG-M2 D6). **Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched
`origin/main` at lane start.
**Inputs:** `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CLOSE.md` (open
items M2-L8, G3-1..3); EIE coordination P-11, P-12.

## Findings to fix (at main 90a4ba5c)

- `engine/gds/scheduler.py:735-797` `_run_louvain`:
  - `db = domain.id`, and `gds.graph.project($graph_name, nodelabels, edgetypes)` is a
    native projection over the whole domain database.
  - Tenants share that database, separated by `n._tenant`, so communities cross tenants
    and `gds.louvain.write` writes `community_id` onto every tenant's nodes. This breaks
    contract C-3 tenant isolation.
  - Relationship evidence that has expired (`expires_at` passed) still shapes the
    communities.
- `engine/scoring/assembler.py:674-725` `_compile_communitymatch`:
  - when either side is null the score is the neutral 0.5; an unequal community scores 0.2;
  - once Louvain has run, an edgeless facility is a singleton community, so it scores
    0.2 instead of 0.5. This is inferred, not measured.

## Objective (all new behaviour behind flags, default **False**)

1. **`gds_tenant_scoped_projection_enabled`**: each Louvain (and node-similarity, if it
   shares the projection code) run is per tenant.
   - The projection contains only that tenant's nodes and relationships (`_tenant` on
     both endpoints and on the relationship when present).
   - The write touches only that tenant's nodes.
   - Projection names are unique per (job, tenant) and are always dropped.
   - Tenants come from the existing allowlist/tenant enumeration; state how. A tenant set
     that cannot be determined fails closed: no write.
   - Use the GDS projection API supported by the deployed GDS version. Verify it against
     the GDS docs (Context7 or official) and cite the version in EVIDENCE.md. Values are
     always passed as `$params`; labels go through `sanitize_label()`.
2. **`gds_projection_evidence_filter_enabled`**: relationships whose `expires_at` has
   passed at run time are excluded from the projection. The exclusion is designed so
   that withdrawn relationship evidence (M2-L9) can be added later without reshaping it.
3. **P-12 measurement (no flag; a test).** On real Neo4j with GDS, measure communitymatch
   for a facility with transaction history vs an edgeless facility, before and after
   Louvain, with and without a query `community_id`. Record the numbers in EVIDENCE.md.
4. **`communitymatch_singleton_as_unknown_enabled`**: a candidate whose community has
   exactly one member is treated as unknown community (the 0.5 branch). Implement this
   only if item 3 confirms the 0.2 regression. Otherwise record "not reproduced" and drop
   the flag.

## Write paths

- `engine/gds/scheduler.py`, `engine/scoring/assembler.py` (communitymatch only),
  `engine/config/settings.py`, `docs/FEATURE_GATES.md`
- `tests/unit/test_m2_gds_*.py`, `tests/integration/m2_gds/**` (new)
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L8/**`

Read-only: packs (including TEST_ONLY plasticos), `engine/config/schema.py`, `chassis/**`,
`engine/boot.py`, every other engine module, EIE, Gate. Pack policy (whether
TRANSACTED_WITH should drive communities) belongs to the pack owner and is not decided
here.

## Acceptance

- L8-1: `test_louvain_communities_do_not_cross_tenants`, real Neo4j + GDS.
  - Fails on main: two tenants' transacting facilities end up in one community, or
    tenant A's run writes tenant B's nodes.
  - Passes with the flag on: each tenant's communities contain only its own nodes, and
    no other tenant's node is written.
- L8-2: an expired relationship is excluded from the projection when its flag is on,
  and still included when the flag is off (characterization).
- L8-3: the P-12 measurement table in EVIDENCE.md, from a test that asserts the measured
  values. If the 0.2 regression reproduces, the singleton flag test shows 0.5 for an
  edgeless facility with the flag on, and the legacy value with it off.
- L8-4: with all flags off, the Cypher and GDS calls are byte-identical to main. Existing
  GDS scheduler and scoring suites pass unchanged, named by id.
- L8-5: when the tenant set cannot be determined, no GDS write happens and a reason is
  logged (no PII).
- L8-6: flags documented, no default changed, nothing skipped, xfailed or weakened.
  `make validate` and `make check` pass.
