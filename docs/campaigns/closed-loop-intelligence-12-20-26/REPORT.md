<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, closed-loop-intelligence, report, benchmark, witness, evidence]
owner: engine-team
status: active
/L9_META -->

# Closed-loop intelligence — work package 6 report (the proof)

Campaign: closed-loop intelligence (decision-driven enrichment and self-improving matching),
approved by the founder on 2026-12-20. This report covers the CEG leg of work package 6: a
planted-signal benchmark and a cross-step witness. Evidence standard, by founder decision of
2026-12-20: a planted-signal synthetic benchmark plus a witness on isolated services, no historical
backtest.

**The signal is planted.** These results show that the mechanism responds to a signal that exists,
on synthetic data. Real-world lift is **UNKNOWN**. No historical backtest was run.

Every number below was read from the run named in [Results](#results). Nothing is estimated.

## What was measured

Whether the two things the campaign built change a ranking in the direction of a known truth, on
the same held-out queries, through the real `sync`, `match`, `outcomes` and `admin` handlers:

- **Decision-driven enrichment.** A match response names, per returned row, the stored fields whose
  value is missing (`evidence_gaps`). Filling the named fields is compared with filling the same
  number of missing fields chosen at random.
- **Self-improving matching.** Outcomes recorded against served rows produce value-lift weight
  candidates; an approver admits them with `apply_weight_proposal`; the next match applies them.

Metrics, per evaluation query, against the planted truth: NDCG@5 and precision@5, and
`known_weight_fraction` as the engine reports it on each row (flag
`match_knownness_coverage_enabled`), averaged over the first five ranked rows. The benchmark does
not compute its own knownness figure.

Where a field is "filled", a `sync` writes its planted true value. That sync stands in for research
by the enrichment engine (EIE). The benchmark measures what a ranking gains once a named field is
known. It does not measure whether research finds the field, or finds it correctly.

## The planted design

Written in `tests/fixtures/closed_loop.py` before the first run, and unchanged since. See
[Changes after the first run](#changes-after-the-first-run).

**Pack.** The synthetic `orbital-logistics` pack (ADR-112), as an overlay built in the test, not a
product pack and not a new pack on disk. The overlay adds the `served_orbit_gate` traversal gate and
its `orbit_class` request field, so one request sees one pool of depots. It declares three more
float properties on `OrbitalDepot`, switches the feedback loop on, and replaces the scoring by four
`candidateproperty` dimensions of equal default weight 0.225 (sum 0.9):

| Dimension | Stored property | Planted role |
|---|---|---|
| `depot_reliability` | `reliability` | predictive |
| `crew_proficiency` | `crew_rating` | predictive |
| `beacon_brightness` | `beacon_index` | noise |
| `berth_congestion` | `congestion_index` | anti-predictive |

Equal weights are the pack author's position before any outcome exists. A missing property scores
0.0, as in the shipped pack.

**Generative process**, per depot, from one seeded generator:

- latent quality `q` ~ Uniform(0, 1). It alone decides true relevance;
- `reliability` = clip(q + e), `crew_rating` = clip(q + e), `congestion_index` = clip(1 − q + e),
  each `e` ~ Normal(0, 0.15) independently, clipped to [0, 1];
- `beacon_index` ~ Uniform(0, 1), independent of `q`;
- `lat` ~ Uniform(−60, 60) and `lon` ~ Uniform(−180, 180): declared on the node, read by no gate
  and no dimension;
- always stored: `depot_id`, `accepts_hazmat` true, `docking_ports` 4 (the pack's gates pass) and
  the pool's orbit class;
- each of the six fields above is withheld (not stored) independently with probability 0.35.

**Truth.** The gain of a depot in NDCG is its `q`. It is relevant for precision when `q` ≥ 0.6. A
depot acted on in a learning match ends in `success` with probability `q`, otherwise `failure`.

**Protocol constants.**

| Constant | Value |
|---|---|
| Pool per query | 20 depots |
| `top_n` of every match | 10 |
| k (NDCG, precision, knownness) | 5 |
| Enrichment budget B | 10 fields per evaluation match |
| Learning queries per seed | 20 (every served row gets one outcome: 200 outcomes) |
| Evaluation queries per seed | 10 |
| Seeds | 1, 2, 3, 4, 5 |

Learning and evaluation are disjoint: different generators (seed offsets 10 000 and 20 000),
different orbit classes, different depots. Outcomes are drawn from a third generator (40 000) and
the control's choices from a fourth (30 000). The test asserts the disjointness.

**Arms.** All five are evaluated on the same evaluation queries. Each arm runs on its own copy of
the evaluation pools (the same planted depots under other ids), so no arm sees another arm's fills.

1. **baseline**: the match as the pack ships it. No enrichment, nothing admitted.
2. **targeted**: fill at most B of the fields the match named in `evidence_gaps` (owner
   `candidate`, `researchable` true, a field name), ordered by `priority_score`, then by the row's
   rank, then in the order the row listed them. Match again.
3. **control**: fill fields drawn uniformly at random, without replacement, from every withheld
   field of every depot of the pool. It never reads the response. On each query it spends exactly
   the number of fields arm 2 spent on that query. Match again.
4. **admitted**: the weights learned from the learning outcomes, admitted through
   `apply_weight_proposal`. No enrichment.
5. **both**: arm 2 under the admitted weights.

**Learning.** Each learning match serves 10 rows. Each served row gets one outcome through the real
`outcomes` handler. The pack's `min_outcomes_for_recalculation` is 200, so the outcome handler's own
loop runs the one recalculation, on the last learning outcome. `learned_weight_auto_apply_enabled`
is off: the recalculation records candidates and applies nothing. The benchmark then admits every
candidate whose `evidence_status` is `value_lift`, runs arms 4 and 5, and reverts.

**Flags.** The campaign's qualification set without the PacketStore
(`GRAPH_ONLY_FLAGS` in the fixture), plus `match_knownness_coverage_enabled` to read the engine's
knownness figure. `learned_weight_auto_apply_enabled` and `feedback_boost_propagation_enabled` are
off, and the test asserts it. The benchmark needs Neo4j only: each outcome carries the scores of the
served row as its fingerprint. The witness below proves, on PostgreSQL, that CEG's recorded match
supplies those same scores when the outcome carries none.

## Results

Run on commit `a53854f3cd4b51737e9bfb76fe35310348596b34` (branch `claude/closed-loop-wp6-ceg`),
clean tree, Neo4j 5.18.1 Enterprise (`neo4j:5.18-enterprise`, no plugin), PostgreSQL 16.15, on
2026-12-20:

```bash
NEO4J_TEST_URI=bolt://127.0.0.1:17687 NEO4J_TEST_USER=neo4j NEO4J_TEST_PASSWORD=<password> \
CEG_REQUIRE_INTEGRATION=1 PACKET_STORE_TEST_DSN=<superuser DSN of a PostgreSQL 16 server> \
.venv/bin/python -m pytest tests/unit/test_closed_loop_fixture.py \
  tests/integration/test_closed_loop_benchmark.py tests/integration/test_closed_loop_witness.py \
  -p no:xdist -q --log-cli-level=INFO
```

Result: `20 passed in 26.10s` (13 unit, 6 benchmark, 1 witness). The table is the test's own
`WP6 table` log lines. Each cell is mean / min / max over the five seeds; each seed's value is the
mean over its 10 evaluation queries.

| Arm | NDCG@5 | precision@5 | `known_weight_fraction`@5 |
|---|---|---|---|
| 1 baseline | 0.7202 / 0.6762 / 0.7542 | 0.5520 / 0.4600 / 0.6600 | 0.8410 / 0.8050 / 0.8800 |
| 2 targeted | 0.8069 / 0.7721 / 0.8306 | 0.6600 / 0.6000 / 0.7600 | 1.0000 / 1.0000 / 1.0000 |
| 3 control | 0.7485 / 0.7221 / 0.7779 | 0.5880 / 0.5000 / 0.6400 | 0.8960 / 0.8650 / 0.9200 |
| 4 admitted | 0.8100 / 0.7721 / 0.8400 | 0.6680 / 0.6000 / 0.7400 | 0.8402 / 0.8079 / 0.8684 |
| 5 both | 0.9010 / 0.8772 / 0.9191 | 0.8120 / 0.7400 / 0.8800 | 0.9868 / 0.9810 / 0.9913 |

Spend, mean over all 50 evaluation queries:

| Arm | Fields filled per query | Of which read by a scoring dimension | Queries that spent all 10 |
|---|---|---|---|
| 2 targeted | 8.38 | 8.38 | 22 of 50 |
| 3 control | 8.38 | 5.46 | 22 of 50 |
| 5 both | 8.58 | 8.58 | 24 of 50 |

NDCG@5 per seed:

| Seed | baseline | targeted | control | admitted | both |
|---|---|---|---|---|---|
| 1 | 0.7174 | 0.8042 | 0.7397 | 0.7933 | 0.8772 |
| 2 | 0.7473 | 0.8306 | 0.7779 | 0.8400 | 0.9020 |
| 3 | 0.6762 | 0.7721 | 0.7316 | 0.7721 | 0.9071 |
| 4 | 0.7542 | 0.8085 | 0.7711 | 0.8268 | 0.9191 |
| 5 | 0.7057 | 0.8192 | 0.7221 | 0.8178 | 0.8995 |

What was learned, per seed. The multiplier is the recorded candidate's `new_weight`; the applied
coefficients are `scoring_meta.weights_used` after admission (the spec's are 0.225 each):

| Seed | `depot_reliability` | `crew_proficiency` | `beacon_brightness` | `berth_congestion` |
|---|---|---|---|---|
| 1 multiplier | 1.3140 | 1.2663 | 0.8584 | 0.7226 |
| 2 multiplier | 1.2539 | 1.3018 | 1.0076 | 0.6713 |
| 3 multiplier | 1.2658 | 1.2658 | 0.9424 | 0.7255 |
| 4 multiplier | 1.2381 | 1.2857 | 0.9471 | 0.6713 |
| 5 multiplier | 1.2539 | 1.3342 | held (`evidence_conflict`) | 0.6076 |
| applied, range | 0.2665 to 0.2842 | 0.2713 to 0.2862 | 0.1857 to 0.2145 | 0.1303 to 0.1563 |

The three earlier complete runs of the same five seeds gave the same table to four decimals.

## What the results show

On this planted data, in every one of the five seeds:

- Filling the fields the match named ranked better than filling the same number of fields at random:
  NDCG@5 0.8069 against 0.7485 in the mean. The smallest per-seed difference is 0.0374 (seed 4).
- Admitted weights alone ranked better than the pack as shipped: 0.8100 against 0.7202.
- Both together ranked better than either alone: 0.9010.
- The recalculation learned the planted direction on evidence: both predictive dimensions got a
  multiplier above 1 and the anti-predictive one a multiplier below 1, each with
  `evidence_status: value_lift`.
- A recorded candidate changed nothing until it was admitted (arms 1 to 3 scored with the spec's
  weights after the recalculation), admission moved the applied weights, and the revert restored the
  applied weights and the ranking exactly.
- After targeted enrichment every one of the first five rows was fully known
  (`known_weight_fraction` 1.0 in all seeds).

The test asserts these relations, in the mean and per seed for NDCG. Precision@5 points the same
way in the mean but is not strict per seed: arm 2 equals arm 3 in seed 1 (0.62) and equals arm 1 in
seed 4 (0.66). The test asserts no precision relation.

## What the results do not show

- **Real-world lift.** UNKNOWN. The truth is a latent variable the benchmark itself generated. No
  real outcome, no real pack and no historical record is involved.
- **That research finds what is named.** Every fill succeeds and is correct. A named field that
  cannot be found, or is found wrong, is outside this benchmark.
- **Why arm 2 beats arm 3, in parts.** Two things differ at once. The control spends 35 % of its
  fields (2.92 of 8.38) on `lat` and `lon`, which the match does not read; a share near one third
  follows directly from the planted design (two unread fields beside four read ones, withheld at the
  same rate). And the control spreads its fields over all 20 depots of the pool, while arm 2 spends
  only on the 10 rows the match returned. The benchmark does not separate the two.
- **That the priority order matters.** Arm 2 spent the whole budget on only 22 of 50 queries. On the
  other 28 the response named fewer than 10 fields and arm 2 filled all of them, so on those queries
  the order in which fields were named played no part. The result supports "fill what the match
  names"; it is weak evidence about `priority_score` as an ordering.
- **Gate-critical gaps.** No gate operand is ever withheld, so a depot excluded by a gate for a
  missing value, and a `gate_critical` gap, never occur here.
- **Depots the match did not return.** A good depot ranked below the tenth row because its evidence
  is missing gets no `evidence_gaps` entry, since it is not in the response. Arm 2 cannot reach it;
  the control can. Its effect is inside the numbers above and is not measured separately.
- **A well-weighted pack.** The overlay starts from equal weights with one anti-predictive
  dimension. A pack whose weights already fit the truth leaves learning less to add, possibly
  nothing.
- **Inversion of a harmful dimension.** The anti-predictive multiplier stayed between 0.61 and 0.73,
  above the pack's penalty threshold of 0.5, so `berth_congestion` kept a positive, smaller
  coefficient (0.13 to 0.16). Learning reduced its weight; it did not turn it into a penalty.
- **Anything about the noise dimension.** Its multiplier was below 1 in three seeds, 1.008 in one,
  and held as `evidence_conflict` in one. Outcomes exist only for the 10 rows each learning match
  served, which were selected by the very scores being evaluated; that selection may be what pushes
  a noise dimension below 1. The benchmark does not test this.
- **Enrichment under admitted weights against a control.** Arm 5 has no random control at the
  admitted weights, so its gain over arm 4 is not compared with blind spending.
- **Statistical significance.** Five seeds, 10 queries each, mean and range. No test was run.
- **Other shapes.** One tenant, one match direction, four `candidateproperty` dimensions, binary
  outcomes, an outcome for every served row.

## The witness walk

`tests/integration/test_closed_loop_witness.py::test_the_loop_from_a_named_gap_to_an_admitted_and_reverted_weight`,
on Neo4j and a PostgreSQL PacketStore, under the campaign's qualification flag set exactly
(`QUALIFICATION_FLAGS` in `tests/fixtures/closed_loop.py`), set with `patch.object` on the real
settings object. The pack is `orbital-logistics` as shipped (`depot_reliability` 0.6,
`port_capacity` 0.3) with its feedback loop on. 24 depots are stored through the `sync` handler; one
arrives without its `reliability`.

| Step | What happens | What the test asserts |
|---|---|---|
| 1 | `match` | Only that depot's row has `evidence_gaps`, and it is exactly `{field: reliability, owner: candidate, node_label: OrbitalDepot, source: dimension, source_ids: [depot_reliability], gate_critical: false, priority_score: 40.0, researchable: true}`. `missing_evidence` names the dimension, `dimension_known` is false, the dimension scores 0.0. `query_evidence_gaps` is empty |
| 2 | `sync` of `{depot_id, reliability}` (in place of EIE's research) | One row synced |
| 3 | `match` again | No row has an `evidence_gaps` entry. The depot's row has `missing_evidence` empty, `dimension_known` true, the dimension score and the stored property equal to the synced value, its score higher by 0.6 × the value, and a better rank. Every other row scores what it scored before |
| 4 | The response of step 3 is stored in the PacketStore as the chassis stores it. Then one `outcomes` request per served depot: `match_id`, `candidate_id`, `outcome`, `outcome_id`, `evaluation_id`, `spec_digest`, and no scores | Every reply says `scoring_context: recorded`. Every outcome node holds the `dimension_scores` of that depot's served row, the `weights_used` of the match, `scoring_context_source: ceg_recorded_match`, the served rank, the PacketStore row id, the evaluation binding, and its `RESULTED_IN` edge from the depot |
| 5 | The outcome handler's own loop, on the 24th outcome | `weights_recalculated` true on that reply only, `weights_applied` false on all. One candidate per dimension, `evidence_status: value_lift`, `applied: false`, reliability multiplier above 1 and port capacity below 1 and above the penalty threshold. No `DimensionWeight` is stored, and a match still applies 0.6 and 0.3 and ranks as in step 3 |
| 6 | admin `apply_weight_proposal {recalculation_id, approver, reason}` | `weights_admitted`, `persisted: true`; the stored weights are the candidates'. The next match's `scoring_meta.weights_used` is the learned multipliers times the spec's weights, rescaled to the pre-learning sum (0.7257 and 0.1743 in this run), and the order of the rows differs |
| 7 | admin `apply_weight_proposal {revert_recalculation_id, approver, reason}` | `weights_reverted`. The next match's `weights_used` and its ranked `(depot, score)` list equal those before admission exactly |

In this run the learned multipliers were 1.5151 (`depot_reliability`) and 0.7279
(`port_capacity`).

Two things the witness records without proving a claim about them:

- It stores the match response itself, with `inflate_ingress`, `deflate_egress` and
  `PacketStore.persist`, the calls `chassis/actions.py` makes. No chassis process runs.
- The PacketStore row of a match holds one `outcome_jsonb`. With 24 outcomes citing one match, the
  row links the last one written; the test asserts that. The other 23 are in Neo4j only.

## Changes after the first run

None to the planted data, the budget, k, `top_n`, the seeds, the arms or the two policies.

Two details were added to the design text before the first run, while the harness was being
written: the outcome generator's own seed offset, and the rule that the control spends exactly what
arm 2 spent on the same query (instead of always spending B).

After the first complete run, three things were added to the test, none of which changes a number:
the cross-seed assertions, which by definition could only be written once the relations had been
observed; the count of queries that spent the whole budget; and a split of the seed runner into
smaller functions.

## NOT RUN

Each of these is outside what this report shows.

**The Odoo leg.** Needs the Odoo Enterprise source, which is not attached to this session (founder
decision 2026-12-20). In a checkout of `cryptoxdog/IB-Odoo_19` with Enterprise available:

```bash
make runtime-test m=plasticos_gate,plasticos_matching,plasticos_enrichment,plasticos_crm_bridge
```

**A Gate-routed run.** Needs a Constellation Gate. Nothing here crosses Gate: the handlers are
called in process. In particular, one assumption is unverified: that the tenant stored on CEG's
recorded match row equals the tenant the `outcomes` handler receives for a Gate-routed packet. The
witness passes the same tenant to both by hand. To run it: bring up CEG with the SDK chassis, a
PostgreSQL PacketStore and the qualification flag set, and a Gate with CEG registered; send a
`match` and then an `outcomes` that cites its `match_id` through Gate for one tenant; then check
that the reply says `scoring_context: recorded`, and that the `actor_tenant` of the stored match row
in `packet_store` equals the tenant on the outcome node.

**A live EIE sweep leg.** No EIE process ran. In the benchmark and the witness a `sync` of the true
value stands in for research. EIE's focus behaviour is covered by EIE's own tests in its pull
request, not by this report.

**The full CEG suite locally.** Not run; CI owns it. Run locally for this work package: the three
new test files (command above), `make validate`, `make check`, and the two new integration modules
in one process with eight neighbouring ones (`test_weight_admission`, `test_feedback_value_lift`,
`test_outcome_recorded_match_fingerprint`, `test_match_response_contract_flags`,
`test_packet_store_pg`, `test_match_handler`, `test_outcomes_handler`, `test_sync_handler`).

**A testcontainer run.** The recorded run used a Neo4j container started by hand and
`NEO4J_TEST_URI`, the path CI uses. The repository's own testcontainer fixture (which also loads the
GDS plugin) was not used for it. To use it: unset `NEO4J_TEST_URI` and run the same command with
Docker available.

## PRs, merge order and operator actions

**Reproduction.** The results table above was run a second time, independently of the run it was
copied from, on a tree identical to `a53854f3` (a fresh Neo4j 5.18 Enterprise container and a fresh
PostgreSQL role, both removed afterwards): `20 passed`, and every figure in the table and in the
per-seed table matched to four decimals.

Every pull request below stops at merge-ready. None was merged by the campaign. Every flag and
parameter it adds ships off.

### Pull requests

| Repository | Pull requests, bottom-up | What |
|---|---|---|
| EIE | #603 | WP1 (pre-existing connect-intel work) |
| EIE | #605 | Sweep contract revision 1: optional `focus_fields` per candidate |
| CEG | #804, #805 | WP1 (pre-existing connect-intel work) |
| CEG | #808 | Test isolation in `tests/unit/test_wave2_handlers.py` (on `main`) |
| CEG | #810 → #811 → #809 | WP2.1 `evidence_gaps` and `query_evidence_gaps` on the match response |
| CEG | #820 (leaf off #809, optional) | Health names the fields the scoring compiler reads |
| CEG | #812 → #813 → #814 → #815 | WP3 outcome lineage: CEG resolves its own recorded match |
| CEG | #817 → #818 | WP4 value-based weight learning |
| CEG | #823 → #824 → #825 → #826 | WP5 weight admission and revert |
| CEG | #827 → #828 → the PR of `claude/closed-loop-wp6-ceg` | WP6: fixture; benchmark and witness; this report |
| Odoo | #822 → #824 → #823 → #825 → #826 | WP1 (pre-existing connect-intel work), into `Staging` |
| Odoo | #828 | WP2.3 rematch after acknowledged evidence |
| Odoo | #829 | Graph-sync drain re-check (existing defect, reproduce-then-fix) |
| Odoo | #830 | WP2.2 a match-driven enrichment run asks only for the fields CEG named |
| Odoo | #831 | WP2.4 the sweep sends CEG's fields as `focus_fields` |

The CEG stack runs from #810 to this report's PR, each PR based on the one before it, and
`Analyze (central Core)` runs on each only once its base is `main`. The Odoo PRs each target
`Staging` and contain the ones before them. Merge each stack bottom-up. Within a repository the
order above is the order; across repositories nothing in the code depends on another repository's
merge, because every consumer path is behind a flag that ships off.

### Operator actions (yours)

1. **Run the Odoo runtime tests and install-smoke where Odoo Enterprise exists**, before merging the
   Odoo PRs: `make runtime-test m=plasticos_gate,plasticos_matching,plasticos_enrichment,plasticos_crm_bridge`.
   For #829, check that its Odoo test fails at `058db64` (test only) and passes at the PR head.
2. **PacketStore**, before `outcome_fingerprint_from_recorded_match_enabled`: turn the PacketStore
   on where CEG learning will run, re-apply `engine/packet/packet_store.sql` (it adds the
   `match_query_id` column, its trigger and index), and backfill older matches as documented in
   `docs/FEATURE_GATES.md`.
3. **Gate**: grant `outcomes` to the Odoo key.
4. **Weight admission constraints.** The first admission in a tenant database creates two node
   property uniqueness constraints, `ceg_dimension_weight_identity` on
   `DimensionWeight (tenant, dimension)` and `ceg_weight_admission_key` on
   `DimensionWeightChange (admission_key)`. The Cypher manual marks existence constraints, not
   uniqueness constraints, as Enterprise-only; the admission tests ran only on Neo4j 5.18 Enterprise,
   so Community is NOT RUN. Before the first admission, check that no dimension has two
   `DimensionWeight` nodes; if one does, the constraint cannot be created and every admission there
   is refused until it is repaired.
5. **Activation order**:
   - CEG `match_evidence_gap_fields_enabled` (with `match_consumer_contract_enabled`) before any Odoo
     run relies on named fields; Odoo's narrowing follows CEG's flag and has no switch of its own.
   - EIE `L9_ENRICHMENT_SWEEP_FOCUS_FIELDS_ENABLED` before Odoo
     `plasticos.gate.sweep_focus_fields_enabled`, or EIE rejects every focused candidate.
   - Odoo `plasticos.gate.match_rematch_auto_enabled` only after the rematch has been watched by hand.
6. **Approving a real weight candidate** (`learned_weight_admission_enabled`, then
   `apply_weight_proposal` with a `recalculation_id`) is yours. `learned_weight_auto_apply_enabled`
   and `feedback_boost_propagation_enabled` stay off.
7. **If EIE #605 is squash-merged**, re-point `CONTRACT_REVISION_REF` in Odoo
   `plasticos_gate/services/gate_sweep.py` and its test, which name EIE branch commit `0d2e692`.

### Open decision

A match-driven Odoo enrichment run asks under the `facility` subject only, so a field CEG names that
the cartridge places under `material` (for example `contamination_tolerance`) is listed as not
mapped and is never requested. Closing that needs a second, `material`-subject request per run.
