<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, evidence, m2-l1, first-proof]
owner: engine-team
status: active
/L9_META -->

# M2-L1 — evidence (CEG-local first proof)

Spec: [SPEC.md](SPEC.md). Design inputs: [FIRST-PROOF.md](../../FIRST-PROOF.md) and
[CENSUS.md](../../CENSUS.md). This lane changes no `engine/**` or `chassis/**` file and no
flag default.

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `a56d54280cec8476aba4a20bed72ef1cc47f16db` (contains M2-L0, #654) |
| Pack | `tests/fixtures/test_only_packs/synthneutral/spec.yaml` r9, sha256 `095e7c6b926a1ae04e1912f68f7f7c6c6afbd36ae92c0e413ac33e3e5f7a4db6` (recorded in `TEST_ONLY.json`) |
| Neo4j / driver | `neo4j:5.18-enterprise` (testcontainers, disposable); `neo4j` driver 5.28.8; Python 3.12.13 |
| Tenants / databases | `synthneutral` (served from the exact committed bytes) and `synthneutral-b` (a re-identified copy in memory, for P08); both wiped before and after each test |
| Test files | **P** = `tests/integration/m2_first_proof/test_first_proof_real_graph.py`; **U** = `tests/unit/test_m2_synthneutral_r9.py` |

## Fixture change (F0 resolved): synthneutral r9

- A scoring dimension, `region_fit`: `communitymatch` of `Station.region` against a new
  optional `queryschema` field `region`. It scores 1.0 for the same region, 0.2 for a
  different one, and 0.5 when either is unknown (`engine/scoring/assembler.py:674-725`).
  Its weight key is `w_region` and its default weight is **0.0**.
- `feedbackloop.outcome_node_label: StationOutcome`, so `handle_outcomes` can record the
  history witness.
- No ontology property changes. `region` and `region_provenance` and `sync_version` were
  already declared on `Station` and mirrored by the EIE cartridge (F-A1-08).

A request that sends no `w_region` scores exactly as r8 did:
`zero_weight_dimension_excluded_enabled` (default on) drops the 0-weight dimension.
- U `test_without_w_region_the_scoring_clause_is_byte_identical_to_the_pack_without_region_fit[defaults]`
- U `test_without_w_region_the_scoring_clause_is_byte_identical_to_the_pack_without_region_fit[w_load_only]`

Manifest and minimality witnesses:
- U `test_r9_declares_only_the_score_term_the_request_field_and_the_outcome_label`
- U `test_test_only_manifest_records_the_r9_bytes`

The r9 note in `TEST_ONLY.json` states that the EIE cartridge counterpart must mirror
whatever of this its cartridge carries; the EIE CTO owns that. The `eie_cartridge`
sha256 is unchanged.

## Proof configuration (set per test, in P's `proof_flags` and `gate` fixtures)

| Flag | Value | Why |
|---|---|---|
| `sync_provenance_precedence_enabled` | true | F1, F10: observed beats enriched; versioned writes |
| `sync_declared_projection_enabled` | true | required by precedence |
| `sync_writer_scoped_line_delete_enabled` | true | the pack declares `line_provenance` (boot check) |
| `sync_writer_node_provenance` | `{odoo-plasticos-sync: observed, enrichment-engine: enriched}` | writer map (empty in code) |
| `zero_weight_dimension_excluded_enabled`, `match_candidate_tiebreak_enabled`, `score_clamp_enabled` | true (their defaults, pinned) | the oracle's assumptions |
| `graph_inference_feedback_enabled`, `graph_inference_trigger_enabled` | false; true only with the recording Gate (`gate`) | F4 |
| `graph_inference_content_key_enabled`, `graph_inference_delivery_ordering_enabled` | true (defaults, pinned) with `gate` | — |
| `inference_geo_usps_zones_enabled` | true with `gate` | the rule maps ZIP `94105` to `West` and refuses `SW1A 1AA` |

Every request sends `w_load: 0.5`, `w_region: 0.5`, `kind_code: K1` and `region: West`.
The independent oracle is `clamp01(0.5 · log(1+max_load)/log(1001) + 0.5 · R)`. With
`max_load` fixed at 900 (`st-heavy`) and 300 (`st-light`):

| R | st-heavy | st-light |
|---|---|---|
| unknown (0.5) | 0.7424 | 0.6630 |
| same region (1.0) | 0.9924 | 0.9130 |
| different region (0.2) | 0.5924 | 0.5130 |

## Acceptance

All rows below: `5 passed` for P and `5 passed` for U on the lane head. No test is
skipped, xfailed or weakened.

- **L1-1 (P01) — demonstrated.** P `test_p01_enriched_fact_with_higher_sync_version_reranks_eligible_candidates`.
  - The base observed rows (v1) rank heavy over light (0.7424 vs 0.6630).
  - An enriched `region: West` for light at `sync_version` 2 is stored as
    `region_provenance: enriched`. The order reverses to light over heavy (0.9130 vs
    0.7424), and every score equals the oracle.
  - Both stations keep `max_load` and `title`, and the observed lines are unchanged.
- **L1-2 (P02 contradiction) — demonstrated.**
  - P `test_p02_observed_contradiction_wins_precedence_and_ranking_follows`. An observed
    `region: East` (observed writer v2) replaces the enriched `West`, and ranking returns
    to heavy over light (0.7424 vs 0.5130). A later enriched `West` at enriched v3 does
    not displace the observed value (precedence), and ranking stays.
  - P `test_p02_higher_version_enriched_contradiction_and_lower_version_is_refused`.
    Enriched `West` at v2, then enriched `East` at v3, so ranking follows `East`. The
    replayed v2 row returns `synced_count 0`, `stale_count 1` and reason
    `stale_sync_version`; the whole-tenant graph snapshot is identical before and after
    (nothing written).
- **L1-3 (P02 dependent inference, characterization) — pinned as the recorded F8/F9 gap
  awaiting D3.** P `test_p02_accepted_finding_losing_support_emits_nothing_and_keeps_the_writeback`.
  1. Observed `postal_code: 94105` makes `infer_geography_from_postal_code` emit one
     finding (`region = West`) to the recording Gate. The obligation is `accepted` /
     `emit`, and `accepted_*` is recorded.
  2. The test then writes the finding back as the enrichment writer would (enriched
     `region: West`, v2). Nothing more is sent, because the finding is already in the graph.
  3. Observed `postal_code: SW1A 1AA` (v3) supersedes the premise, and the rule no longer
     fires. The obligation becomes `decision = status = no_findings` with `accepted_*`
     byte-identical and `pending_key` null. Still only the one emission: **CEG sends no
     retraction** (F9).
  4. `region: West` (enriched) is **still stored** (F8), and it **still ranks light first**
     (0.9130 vs 0.7424).

  This is evidence for operator decision D3, not a claim of withdrawal.
- **L1-4 (observed truth and history) — demonstrated.**
  - Observed truth: every P test asserts that the stations' `max_load`, `title` and their
    provenance companions, and the observed `HANDLES` lines, are equal before and after
    every step.
  - History: in the observed-contradiction test, an outcome is recorded with
    `handle_outcomes` after the P01 step (fingerprint: active dimensions, weights, gates,
    direction, candidate count). After the contradiction its `StationOutcome` node is
    unchanged.
  - Reproduction: after every match, the caller-side record (database, executed Cypher,
    bound parameters, ids, scores) is replayed against the graph as it then stood, and
    reproduces the same ids, order and scores (`World.reproduce`).
- **L1-5 (P08) — demonstrated.** P `test_p08_an_enriched_row_for_another_tenant_changes_nothing_here`.
  The trigger is on. Base rows and an enriched `region: West` for `st-light` are synced
  into `synthneutral-b`. Tenant A's whole-graph snapshot, its obligations and its ranking
  are unchanged, and every Gate send after that point names tenant B.
- **L1-6 — demonstrated.**
  - Every flag is set in P's fixtures; no default changed.
  - The pack change is the three declarations above, and its digest and r9 note are
    recorded.
  - Existing tests in the write paths pass unedited (177 passed together with U):
    - `tests/unit/test_pack_provenance.py`
    - `tests/unit/test_sync_provenance.py`
    - `tests/unit/test_sync_version_guard.py`
    - `tests/unit/test_unlive_contract_refusal.py`
    - `tests/unit/test_boot_init_schema.py`
    - `tests/integration/test_unlive_contract_refusal.py`
    - `tests/integration/test_sync_provenance_precedence.py`
    - `tests/integration/test_sync_version_guard.py`
    - `tests/integration/test_boot_init_schema.py`
  - The two `test_boot_init_schema` files also read synthneutral and were run.
  - None of these files was edited.
- **L1-7 — this document.**
- **L1-8 —** `make validate` and `make check` pass at the lane head (see the PR body).

## FIRST-PROOF steps 3–6 (CEG-local) → tests

| FIRST-PROOF step | Test ids (P) |
|---|---|
| 3 Materialization (enriched value stored with provenance and version) | `test_p01_…`, `test_p02_higher_version_…` |
| 3b Graph inference (obligation states on a recording Gate) | `test_p02_accepted_finding_losing_support_…`, `test_p08_…` |
| 4 Reevaluation changes ranking in the expected direction | `test_p01_…` |
| 5a Contradiction (observed; enriched at a higher version; lower refused) | `test_p02_observed_contradiction_…`, `test_p02_higher_version_…` |
| 6a CEG stops relying on the contradicted value | `test_p02_observed_contradiction_…`, `test_p02_higher_version_…` |
| 6b Dependent inference after its premise is superseded | `test_p02_accepted_finding_losing_support_…` (characterization: **still relied on**, F8/F9) |
| 6c Observed truth intact | all P tests (`observed_truth`) |
| 6d History intact | `test_p02_observed_contradiction_…` (outcome node, caller-side records) |
| P08 tenant-negative | `test_p08_…` |

## Not claimed

- **Gate transport** (step 2). A recording Gate double stands in. No packet crossed a real
  Gate, and Gate's keyed dedup is not observed.
- **EIE intake and consumption** of the emitted finding. `accepted` is the double's intake
  ack.
- **The write-back by EIE.** The test seeds the enriched `region` row itself.
- **Withdrawal** (step 5b) of a scalar enriched value: not representable (F8). **Retraction**
  of an accepted finding: absent (F9). Both await operator decision D3.
- Graph valid-time history (F11). History here means the append-only outcome node and
  the caller-side records.
- Any default activation, staging capability for outcomes (`outcomes` is granted by the
  test environment's bypass, `engine/handlers.py:301-320`, not by the pack), or any
  production claim.

## Rail hand-off package for the EIE CTO (proposal)

1. **Pack.** synthneutral r9 (sha256 above). EIE's cartridge counterpart mirrors whatever
   of `region_fit`, `queryschema.region` and `feedbackloop` its cartridge carries; the
   CEG-side ontology is unchanged from r8.
2. **Flags** for the rail's `graph` service: the table above. Precedence, declared
   projection, scoped line delete and the writer map are needed for enriched rows; the
   trigger, feedback, content key and delivery ordering are needed for the inference
   case; `inference_geo_usps_zones_enabled` is needed for the `94105` / `SW1A 1AA` premises.
3. **Expected outcomes per step** (stations `st-heavy` 900, `st-light` 300; request
   `kind_code K1`, `region West`, `w_load 0.5`, `w_region 0.5`):

   | Step | CEG obligation (`st-light`) | CEG graph (`st-light`) | Ranking |
   |---|---|---|---|
   | base observed rows (v1) | `no_findings` (no postal code) | `max_load 300`, no region | heavy, light |
   | observed `postal_code 94105` (v2) | `emit` → `accepted` (one `region West` finding) | `postal_code 94105 observed` | heavy, light |
   | EIE write-back: enriched `region West` (v2) | no new send (already in the graph) | `region West enriched` | **light, heavy** |
   | observed `postal_code SW1A 1AA` (v3) | `no_findings`, `accepted_*` kept, **no send** | `region West enriched` still stored | **light, heavy** (F8/F9) |
   | alternative 5a: observed `region East` | — | `region East observed` | heavy, light |
   | alternative 5a: enriched `region East` (v3), then enriched v2 replay | — | `East enriched`; v2 refused `stale_sync_version` | heavy, light |

   When an enriched input it relied on is superseded, CEG emits **nothing** today. No
   retraction is sent, and the earlier write-back stays until a later non-null value
   replaces it.
