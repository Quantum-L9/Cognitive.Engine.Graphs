<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [evidence, eie-ceg-conv, gds, louvain, communitymatch, p-11, p-12, tenant-isolation]
owner: engine-team
status: active
/L9_META -->

# P-11 and P-12: Louvain scope and `community_match` — disposition from CEG `main`

This document is evidence for EIE gate G3 (UP-9, the PlasticOS-mapped
observed-association proof), register item C12. It **changes no behaviour**: it
re-derives EIE findings P-11 and P-12 from current CEG code and gives each a
disposition. Fix options are listed for the CEG engine owner; none is decided here.

- CEG base: `main` @ `19423dc73eb7777eca0f78f893e88bb074a0d771`. Every `path:line` below is at this revision.
- Source of the findings: EIE #535, branch `agent/claude/cr-iii-iv-consolidated` @ `3529aac9`,
  `docs/campaigns/eie-capability-realization-iii-iv-12-03-26/BLOCKERS.md` lines 31-32.
  Its author marked them *not re-verified*, and its line numbers refer to an older CEG revision.
- Pinned by: `tests/unit/test_louvain_scope_characterization.py` (no database).
- Observed in a live database by: `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L8/EVIDENCE.md`
  (Neo4j 5.18.1 enterprise, GDS 2.6.2).

## Dispositions

| Finding | Disposition | One line |
|---|---|---|
| P-11 | **PARTIAL** | True as stated under default settings. Opt-in flags (M2-L8, WITHDRAWN-READERS) scope the projection to a tenant and drop expired and withdrawn edges. No setting filters negative-polarity evidence or weights edges. Whether the job runs in a deployment is UNKNOWN. |
| P-12 | **CONFIRMED** | Under default settings an edgeless facility scores 0.2 after Louvain instead of 0.5. This delta was observed in a live database (M2-L8 L8-3). The singleton-as-unknown fix exists but is opt-in and off. |

The flags that matter, all at `engine/config/settings.py`:

| Setting | Line | Default |
|---|---|---|
| `gds_enabled` | 190 | `True` |
| `relationship_withdrawal_enabled` | 752 | `False` |
| `withdrawn_edges_excluded_enabled` | 761 | `False` |
| `gds_tenant_scoped_projection_enabled` | 1229 | `False` |
| `gds_projection_evidence_filter_enabled` | 1233 | `False` |
| `communitymatch_membership_scoring_enabled` | 1389 | `False` |
| `communitymatch_singleton_as_unknown_enabled` | 1396 | `False` |

The defaults are pinned by `test_every_scope_and_evidence_flag_defaults_off` and
`test_gds_is_enabled_by_default`. Which values a deployment sets is UNKNOWN: no
deployment environment is readable from this repository.

---

## P-11: Louvain scope

### Route selection

`GDSScheduler._run_louvain` (`engine/gds/scheduler.py:859`) picks one of two paths:

- **The Cypher projection** (`_run_projected_louvain`, `:1003`). It is used when
  `gds_tenant_scoped_projection_enabled`, `gds_projection_evidence_filter_enabled`
  or `withdrawn_edges_excluded()` is true (`:865-868`). Since 2027-01-01 the last one
  counts only while a relationship the job projects is withdrawn, or that cannot be
  established (`docs/FEATURE_GATES.md`, "Withdrawn edges excluded").
- **The native projection** otherwise, which is the default.

`withdrawn_edges_excluded()` is true only when both `withdrawn_edges_excluded_enabled`
and `relationship_withdrawal_enabled` are on (`engine/utils/withdrawn_edges.py:33-37`).

### Q1. Does the projection filter on `_tenant`?

- **Default: no.** The native statement is
  `CALL gds.graph.project($graph_name, {node_labels}, {edge_types})`
  (`engine/gds/scheduler.py:915`). It projects every node of the listed labels and
  every relationship of the listed types in the domain database. Neither statement
  in this path names `_tenant`. Pinned by
  `test_default_louvain_is_the_native_unscoped_unweighted_projection`.
- **With `gds_tenant_scoped_projection_enabled`: yes.**
  - `louvain_projection_cypher` adds `source._tenant = $tenant` (`:164`) and, on the
    relationship, `target._tenant = $tenant` and
    `(r._tenant IS NULL OR r._tenant = $tenant)` (`:165`).
  - The job runs one projection per tenant (`_run_tenant_louvain`, `:1099`), and its
    write is limited to `n._tenant = $tenant` (`louvain_tenant_write_cypher`, `:182`).
  - Tenants come from the projected nodes' `_tenant`, narrowed to the tenant
    allowlist (`_louvain_tenants`, `:963`). A node without a string `_tenant`
    fails the job closed, and nothing is written.
  - Pinned by `test_tenant_flag_scopes_both_endpoints_and_the_relationship`.

### Q2. Does it filter withdrawn, expired or negative evidence?

| Evidence state | Default | Opt-in | Where |
|---|---|---|---|
| Expired (`expires_at` passed) | projected | left out with `gds_projection_evidence_filter_enabled` | `projection_evidence_predicates`, `engine/gds/scheduler.py:133-140`, applied at `:167` |
| Withdrawn (`_withdrawn`) | projected | left out with `withdrawn_edges_excluded()` | `live_edge("r")` at `:169`; the helper is `engine/utils/withdrawn_edges.py:40-42` |
| Negative (`polarity = "negative"`) | projected | **projected in every flag combination** | no predicate exists |
| `assertion_status` (`observed`, `reported`, `inferred`) | projected | projected in every flag combination | no predicate exists |

Supporting facts:
- `polarity` and `assertion_status` are relationship properties. Sync validates them
  (`engine/sync/generator.py:1135-1136`, `:1287-1296`) and writes them onto the edge
  with `r += row.props, r._tenant = $tenant` (`:1488`).
- The scoring readers do honour them: `engine/scoring/evidence_priority.py:234`
  admits only `admitted` and `positive` observations. Louvain does not.
- Withdrawn readers (#712, #713) and the #745 coverage guard
  (`tests/architecture/test_withdrawn_reader_coverage.py`) make GDS honour
  `_withdrawn`. They do so only when `withdrawn_edges_excluded()` is on. A native
  projection cannot test a property, which is why `:868` routes withdrawn
  exclusion to the Cypher projection.
- Pinned by `test_evidence_flag_leaves_out_expired_relationships`,
  `test_withdrawn_flags_leave_out_withdrawn_relationships`, and the 8-way
  `test_no_flag_combination_filters_polarity_or_weights_edges`.

### Q3. Is `community_id` written weighted or unweighted?

**Unweighted, in every mode.**
- No projection carries `relationshipProperties`. The native call takes only labels
  and types (`:915`). The Cypher projection's `dataConfig` holds only labels and
  `relationshipType` (`:170-172`).
- No Louvain call passes `relationshipWeightProperty`: see `:923`, `:1084` and `:1110`.
- Pinned by the default test and the 8-way test.

### Q4. Is `_run_louvain` scheduled or reachable?

The code paths are reachable. Whether any deployment declares a Louvain job is UNKNOWN.

**Boot path:**
1. `engine/boot.py:145`: `if settings.gds_enabled:`, which defaults to `True`.
2. `:149`: for each domain the loader admits, it calls `_start_domain_scheduler` when `spec.gdsjobs` is non-empty.
3. `:260-261`: `scheduler.register_jobs()`, then `scheduler.start()`.
4. `engine/gds/scheduler.py:406-407`: a `cron` job is registered with `_register_cron_job`. A `manual` job is only logged (`:409`).
5. A cron fire calls `execute_job`, which calls `_run_louvain` (`:742-747`).

Pinned by `test_a_cron_louvain_job_is_registered_and_a_manual_one_is_not`.

**Admin path:**
- `engine/handlers.py:3463-3468` (`trigger_gds`) and `:3908-3921` (`gds_trigger`)
  call `_get_or_create_scheduler` (`:4775`), then `scheduler.trigger_job`
  (`engine/gds/scheduler.py:1875`).
- Both require the tenant's admin capability.

**Declarations:**
- Domain specs are read from `settings.domains_root` = `./domains`
  (`engine/config/settings.py:169`). That directory is not in this repository.
- The only Louvain job here is in fixtures. One is
  `tests/fixtures/test_only_packs/plasticos/spec.yaml:646-657`: `louvain_community`,
  `cron 0 2 * * *`, `Facility` / `TRANSACTED_WITH`, writing `community_id`.
- **Whether a deployed PlasticOS spec declares this job, and whether that deployment
  sets any of the flags above, is UNKNOWN.** Answering needs the deployed domain
  directory and environment, which only the operator holds.

### P-11 verdict: PARTIAL

| Claim in #535 | On `main` @ `19423dc7` |
|---|---|
| Not tenant-scoped | **Confirmed by default.** Refuted when `gds_tenant_scoped_projection_enabled` is on. |
| No evidence-state filter | **Confirmed by default.** Expired and withdrawn edges are excluded only behind opt-in flags. Negative and `assertion_status` are not filtered in any mode. |
| `community_id` unweighted | **Confirmed** in every mode. |
| Runs in a deployment: UNKNOWN | **Still UNKNOWN.** The code is reachable (boot cron and admin trigger), but deployed specs are not readable here. |

---

## P-12: `community_match`

### The expression

`ScoringAssembler._compile_communitymatch` (`engine/scoring/assembler.py:675`) compiles, by default:

```
CASE
  WHEN candidate.<prop> IS NULL OR $<query> IS NULL THEN 0.5
  WHEN candidate.<prop> = $<query> THEN <bias>
  ELSE 0.2
END
```

The two forms are at `:727-729`, and at `:719` for `soft_match`.

**Inputs:**

| Branch | Inputs | Value |
|---|---|---|
| unknown | the candidate's community property is null (never written: Louvain has not run, or the node is outside the projection), **or** the query omits `community_id` | **0.5** |
| equal | the candidate's community equals the query's | **`bias`**: the declared value, otherwise 1.5 (legacy, `:700`; the dimension clamp cuts it to 1.0). With `communitymatch_membership_scoring_enabled` an undeclared bias is 1.0 (`:698`). The PlasticOS fixture declares **0.92** (`tests/fixtures/test_only_packs/plasticos/spec.yaml:526-533`). |
| other | both non-null and different | **0.2** |

Pinned by `test_default_communitymatch_branch_values` and
`test_an_undeclared_bias_is_the_legacy_1_5`. Both evaluate the compiled CASE with a
strict parser that fails on any other shape (`test_parser_rejects_a_shape_it_does_not_know`).

### The singleton effect

Louvain assigns every projected node a community. A `Facility` with no
`TRANSACTED_WITH` edge is a one-member community: it is projected by label, and the
Cypher projection keeps it through `OPTIONAL MATCH`. Its `community_id` is no longer
null, so it leaves the 0.5 branch for 0.2 whenever the query supplies a
`community_id`. A null query side still scores 0.5.

- **Observed (ACCEPTANCE R13):** M2-L8 `EVIDENCE.md`, section L8-3, measured it in a
  live Neo4j 5.18.1 / GDS 2.6.2 with the shipped defaults. An edgeless facility
  scores 0.5 before Louvain and **0.2 after** for both query communities. A
  transacting facility scores 1.5 on a match and 0.2 on a mismatch. The table is
  identical under the native and the tenant-scoped projection.
- **Pinned at unit level:** `test_default_singleton_scores_mismatch_not_unknown`
  gives (0.5 before, 0.2 after).
- **The existing fix, opt-in:** `communitymatch_singleton_as_unknown_enabled` adds
  the singleton predicate. It counts members that share the candidate's community
  within the candidate's own `_tenant` (`:733`, applied at `:707-711`), and routes a
  singleton to 0.5. Real matches and mismatches are unchanged. Pinned by
  `test_singleton_flag_scores_a_singleton_as_unknown`. It defaults to `False`.

### P-12 verdict: CONFIRMED

Under default settings, publishing `TRANSACTED_WITH` edges and running Louvain
lowers every edgeless facility's `community_match` from 0.5 to 0.2 when the query
carries a community. The effect is observed, not assumed. A mitigation exists in
code, but it is off.

---

## Fix options — for the CEG engine owner; not decided here

### P-11

| Option | Change | Trade-offs |
|---|---|---|
| A. Turn on the existing flags in the deployment | `gds_tenant_scoped_projection_enabled`, `gds_projection_evidence_filter_enabled`, and (with `relationship_withdrawal_enabled`) `withdrawn_edges_excluded_enabled` | No code change. One projection per tenant (more GDS runs). The job fails closed if any projected node lacks `_tenant`. Community ids move into per-tenant ranges (`tenant_community_base`, `:193-207`), so stored `community_id` values change on the first run. Negative polarity is still projected. |
| B. Extend `projection_evidence_predicates` with polarity and/or `assertion_status` | One more entry in the list at `engine/gds/scheduler.py:133-140`, which its docstring names as the extension point | Smallest code change. Negative evidence stops shaping communities, matching what `evidence_priority.py:234` already does for scoring. Applies only on the Cypher path, so it needs one of the option A flags. Changes communities. Needs a flag and a test. |
| C. Weighted Louvain | Project a relationship weight (for example `confidence`) and pass `relationshipWeightProperty` | Communities reflect evidence strength. Needs a declared weight semantics and a GDS API check. Larger change, and community output changes. |
| D. Pack policy | Remove `louvain_community`, or `TRANSACTED_WITH` as its edge type, from the PlasticOS pack until A/B land | No engine change. Removes community signal entirely; `community_match` then always scores 0.5. |

### P-12

| Option | Change | Trade-offs |
|---|---|---|
| A. Turn on `communitymatch_singleton_as_unknown_enabled` | Deployment setting | No code change. One `COUNT { MATCH (peer…) }` per candidate per match query, which costs query time on large candidate sets. A candidate without `_tenant` keeps the legacy branches. |
| B. Neutralize the dimension in the pack | `w_community` weight 0, or drop the dimension | No engine change. Loses the real match/mismatch signal for transacting facilities. |
| C. Do not run Louvain for this pack | Same as P-11 option D | Every facility scores 0.5, so there is no delta and no signal. |
| D. Gate G3 on a measured re-run | Re-run M2-L8 L8-3 against the deployed pack's declared bias (0.92) and flags | Evidence only: decides whether the 0.5→0.2 delta is acceptable for UP-9, and changes nothing. |

---

## Addendum 2026-12-20 (LANE-D): P-11 option B is implemented, default off

Everything above describes `main` @ `19423dc7` and is unchanged. Since then:

- `gds_projection_qualified_evidence_enabled` (default `False`) implements fix option
  P-11 B. With it on, a relationship whose `polarity` is not `positive` or whose
  `assertion_status` is not `observed` is not projected. `docs/FEATURE_GATES.md`,
  "GDS qualified-evidence projection (LANE-D)".
- The rows "Negative" and "`assertion_status`" of the Q2 table therefore read
  "projected" by default and "left out with `gds_projection_qualified_evidence_enabled`".
- `test_no_flag_combination_filters_polarity_or_weights_edges` still holds with the
  new flag off. `test_qualified_flag_filters_polarity_and_status_in_every_combination_and_never_weights`
  pins the flag on.
- Edges are still unweighted in every mode (Q3 unchanged).
- P-12 was re-measured on the PlasticOS pack with its declared bias 0.92 (option P-12 D):
  `docs/evidence/lane-d-relationship-intelligence.md`.
