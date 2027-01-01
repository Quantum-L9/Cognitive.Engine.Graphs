<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, evidence, l9-domain-operationalization-01, domain-settings, qualification]
owner: engine-team
status: active
/L9_META -->

# `l9-ops` with its own settings beside PlasticOS, 2027-01-01

Measured before `l9-ops` 0.12.0-reviewed (sha256 `55b6369d…`, [`PACK-REVIEW-0.12.0.md`](PACK-REVIEW-0.12.0.md)) and the
four currentness settings go live. CEG `main` at `af444e5f` (#988), Neo4j 5.18 Enterprise with GDS 2.6.2, both tenants in
one CEG, deployed packs and settings from `.l9/deployment.yaml`. The two-writer part: #990 at `1c3245d4`, on `main` since
`5ecc7dce`. All data is synthetic. This is a measurement, not an
approval.

**Result:** the four settings do for `l9-ops` what [`FEATURE_GATES.md`](../../FEATURE_GATES.md) says, and PlasticOS is
what it was in v2.9.0. Pack 0.12.0 and the four settings belong in one deployment. Switching them off again is safe for
what is stored, but stops most of the `l9-ops` feed (F-QUAL-6).

## PlasticOS, compared with v2.9.0

A fixed day of PlasticOS (loads, the two scheduled jobs, 9 questions in both directions) was recorded in a checkout of
v2.9.0 and repeated here while `l9-ops` loaded, ended relations, answered questions and ran a job over ended relations.

| Compared | Result |
|---|---|
| Acknowledgements, stored graph, jobs, communities | equal |
| Answers: who, order, score | equal |
| Text of every statement sent to the PlasticOS database | equal |
| Fields that v2.9.0 does not send | `match_id`, `evaluation`, `scoring_meta.weights_used`; from the two evaluation settings of the deployment contract, not from these four |

It holds for `l9-ops` before, after and at the same time as each step; with the similarity job skipped, as in production,
and switched on; with the 0.12.0 and the 0.8.0 pack: 16 runs. The comparison can fail: with the four settings on for the
whole process the acknowledgements and the statements differ.

## Each setting, for `l9-ops` alone

Two loads of three invented repositories: the second states 6 relations and ends the 16 of the first. Then the first arrives
again, late.

| On | Ended relations | Late older load: relations | Late older load: nodes | Status words |
|---|---|---|---|---|
| none | withdrawal refused | stored | overwrite | none |
| withdrawal | marked, still counted | 16 refused | overwrite | none |
| withdrawal, excluded | marked, left out | 16 refused | overwrite | none |
| excluded | CEG refuses to start | | | |
| stale row guard | withdrawal refused | stored, nothing changes | 9 skipped | none |
| fact status | withdrawal refused | stored | overwrite | confirmed, unconfirmed |
| all four | marked, left out, listed as retired | 16 refused | 9 skipped | confirmed |

With all four: the same load again changes nothing, and the same loads into an empty graph give the same graph and the
same answers. When one of two dependencies on a repository ends, its `observed_dependents` falls from 0.5 to 0.333. A
Louvain and a similarity job over `l9-ops` leave ended relations out.

## Findings

| | Finding | What follows |
|---|---|---|
| F-QUAL-1 | With `SYNC_PROVENANCE_PRECEDENCE_ENABLED` on and `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED` off, CEG starts, is healthy and ready, and serves neither domain (with 0.8.0: not PlasticOS). v2.9.0 does the same. `PACK-REVIEW-0.11.0.md` says the start is refused | keep both as they are |
| F-QUAL-2 | With both on, the feed's repository rows are refused one by one while `status` says `success` and `synced_count` is 0: the lowering sends no `line_provenance` | resolved for `l9-ops` by #990: see "The two-writer contract beside `l9-ops`" |
| F-QUAL-3 | 0.12.0 without the four settings shows superseded references as current, without a status. 0.8.0 scores them lower | pack and settings in one deployment |
| F-QUAL-4 | 0.8.0 with the four settings still counts ended relations in `observed_dependents` and `capability_breadth`, and has neither the guard nor the status words, because it does not declare them | the settings need 0.12.0 |
| F-QUAL-5 | Withdrawal without the stale row guard: a late older load is refused for relations and overwrites nodes. `capability_breadth` of a repository fell from 0.333 to 0 | switch the two on together |
| F-QUAL-6 | After switching off, a load from the lowering is stored by half: nodes are accepted, every batch of relations is refused, because its rows carry `evidence_version`. Without it, relations already stored with a version are refused too | stop the feed while the settings are off |
| F-QUAL-7 | In an early head of #990 every loaded `Repository` got `revision_provenance` and `packet_id_provenance` `enriched`, although the feed observed the values | fixed in #990 before its merge |
| F-QUAL-8 | In the same head a newer row without labels did not replace a value labelled `observed`, and an emptied value stayed, while `sync_version` moved on and `status` said `success` | fixed in #990 before its merge |

## The two-writer contract beside `l9-ops`

#990 lets `l9-ops` leave the contract (`SYNC_LINE_PROVENANCE_MARKER_ENABLED` false in its entry) while the process has it
on for PlasticOS. Measured with both settings and the writer map, and with extension capture as well:

- **`l9-ops`, all four settings on:** after every load the graph is the one with the contract off, the time of a withdrawal
  aside: for a feed without a writer, with an unmapped and with a mapped one. The guard skips the late rows, withdrawal
  ends 16 relations, and switching the contract on over a graph that is there changes nothing.
- **A row labelled `enriched`** is refused and nothing is written, also with the process-wide refusal switched off.
- **PlasticOS beside it** is what v2.9.0 is with the same settings, a second, enriching writer included; with the
  similarity job skipped and switched on.

## Switched off again

- All 16 marks stay. Nothing stored changes by the restart.
- Readers count the ended relations again (4 references instead of 1) and give no status word.
- With withdrawal and exclusion left on, ended relations stay left out. That is the last safe step back.
- Switched on again, the answers are those from before. Relations loaded without a version meanwhile take their version
  with the next load and can be ended.

## Also measured

- **Feedback loop (0.12.0):** outcomes make proposals, none is applied, no `l9-ops` answer changes, and PlasticOS gets no
  transaction.
- **A second writer** keeps its own statement and cannot end the feed's. PlasticOS refuses a withdrawn trade whole while
  `l9-ops` has withdrawal on.
- **Readers:** the two released readers accept every answer of 0.12.0.
- **Time**, 142,000 rows, settings off and on: first load 48.6 s and 51.2 s, the same again 46.1 s and 34.1 s, next day
  44.8 s and 54.2 s, 90,000 withdrawals 48.5 s. Afterwards `capability_providers` took 817 ms and 778 ms,
  `repository_references` 173 ms and 478 ms.
- **To measure these two again:** give the JSON of `handle_match` for both directions to each released reader, with the
  settings on and off; it must accept it. For the times send 2,000 repositories, 10,000 capabilities with one `PROVIDES`
  each and 40,000 references with their two relations through `handle_sync`, 500 rows a batch, and take the median of ten
  questions after two that are not counted.

## Not run

Recorded matches on a real Postgres, pack receipts, Gate signatures, the `subgraph`, `resolve` and causal actions of
PlasticOS beside `l9-ops`, and anything in staging or production.

## Repeat it

`NEO4J_TEST_URI` names a Neo4j Enterprise with GDS. Then run
[`test_qualify_plasticos_isolation.py`](../../../tests/integration/test_qualify_plasticos_isolation.py) and
[`test_qualify_l9_ops_settings.py`](../../../tests/integration/test_qualify_l9_ops_settings.py);
[`test_qualify_l9_ops_pack_0_12.py`](../../../tests/integration/test_qualify_l9_ops_pack_0_12.py) for the feedback loop and
F-QUAL-1 and 2, [`test_qualify_second_writer.py`](../../../tests/integration/test_qualify_second_writer.py), and
[`test_qualify_two_writer_domain.py`](../../../tests/integration/test_qualify_two_writer_domain.py). No CI job runs them.
