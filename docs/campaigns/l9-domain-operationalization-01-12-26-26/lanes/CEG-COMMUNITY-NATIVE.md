<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, plasticos, gds, louvain, withdrawal, topology, isolation]
owner: engine-team
status: active
/L9_META -->

# CEG-COMMUNITY-NATIVE: withdrawing relations of one domain leaves the communities of another alone

Brief-SHA256: ce10efec75ed4eb1ac9edf9a84e17b213dfb25d90f575ff86aadaca8e64dec40

The CTO supplied this digest. The builder did not recompute it.

## Objective

Two repairs in existing code, so that L9's graph can end its older relation sets without touching PlasticOS. No new
setting and no new lifecycle mechanism. All settings stay off by default.

## What was wrong (main, ef44ac61)

**The community job.** With `WITHDRAWN_EDGES_EXCLUDED_ENABLED` on, the job left the native projection for the Cypher
one, even when nothing was ever withdrawn. Both project the same graph, but Louvain groups it differently. The setting
is per process, so PlasticOS got the change too. Measured on 60 facilities with 90 random trades, five requests each:

| Random graph | Same groups | Largest change of a score | Requests with another order |
|---|---|---|---|
| 1 | no | 0 | 0 of 5 |
| 2 | no | 0.072 | 2 of 5 |
| 3 | no | 0.072 | 3 of 5 |

**The lowering.** Topology leaves `tracked_tree_oid` out of a coverage record when the producer bound no source tree.
The tool read the key unconditionally, so one such packet stopped the whole load with a `KeyError`.

## The rule for the projection

With the setting on, the job asks its own database: is a relation withdrawn that the native projection would read? That
is a relation of the types it projects, between nodes of the labels it projects.

- Only the answer "none" keeps the native projection.
- A withdrawn relation, a failed question or an unclear answer gives the Cypher projection, which skips withdrawn ones.
- It asks a second time once the native projection is finished. A withdrawal that arrived after the first answer may be
  in that projection, so it is dropped unused and the Cypher one is built.
- Tenant scope, the evidence filter and qualified evidence give the Cypher projection as before. Nothing is asked then.

The brief names the types only. A relation between nodes the job does not project is in neither form, so the
label condition avoids a change of form that would alter nothing else.

**Every caller that chose its projection by this setting:**

| Caller | Rule |
|---|---|
| Louvain | the rule above |
| Stable Louvain (`stability_runs`) | the same, asked for each of its runs, because each is a Louvain run of its own |
| Node similarity | the same. Its result can depend on the form where neighbours tie at the `topK` bound |
| Node similarity per tenant | unchanged: it always uses the Cypher projection, with the setting on or off |
| Co-occurrence, reinforcement, temporal recency, causal chain | unchanged: they read relations directly and project nothing |

**Cost.** The question reads the relations of those types until it finds a withdrawn one. On a graph with 100,000
facilities and 1,000,000 trades it took 0.45 to 0.56 s when none was withdrawn, and 0.02 s when it met a withdrawn one
early. It is asked twice per run and grows with the number of relations. Louvain itself took 9 s there. An index would
need a schema change per type, and the gain does not pay for it.

**What remains.** When a PlasticOS trade is withdrawn, the job moves to the Cypher projection and the groups may
change in more than that trade. It stays there until the trade is stated again.

## The rule for coverage over no source tree

- The packet is lowered like any other.
- Its coverage is reported in `manifest.jsonl` as `partial`, Topology's word for incomplete, with `tracked_tree_oid`
  null. A family stated as `complete` is reported as `partial` too.
- `--reconcile` retires no fact on it. That holds when the newest packet is the one without a tree, and also when the
  packet that last stated the fact was: its count of excluded files is what a later packet is compared with, and nobody
  can check that count. Such a fact stays unconfirmed until a packet states it again.

## Acceptance criteria

| # | Criterion | Test |
|---|---|---|
| 1 | The native projection stays while no relation the job reads is withdrawn; the other reasons are unchanged | `test_on_a_projection_stays_native_only_on_a_clear_answer`, `test_on_another_reason_for_the_filtered_form_asks_nothing`, `test_on_every_stability_run_asks_for_itself` |
| 2 | Proof A: settings on and off give the same groups, scores and order | `test_the_settings_change_no_group_score_or_order`, on three random graphs |
| 3 | Proof B: a withdrawn `l9-ops` relation does not move the PlasticOS job; a withdrawn trade does and is not counted | `test_only_a_withdrawn_trade_of_plasticos_moves_its_job` |
| 4 | No withdrawal is missed | `test_on_a_projection_stays_native_only_on_a_clear_answer`, `test_a_withdrawal_during_the_run_is_not_counted` |
| 5 | With the settings off every query is byte-identical | `test_off_is_byte_identical`, its recorded digests unchanged |
| 6 | A packet with coverage over no tree is lowered, reported as incomplete and retires nothing | `test_coverage_over_no_source_tree_is_lowered_and_reported_as_partial`, `test_an_unqualified_absence_retires_nothing` (`no-tree-key`, `stated-over-no-tree`) |

The tests on Neo4j are in `tests/integration/m2_gds/test_community_native.py`. All six of them fail on `ef44ac61`.
