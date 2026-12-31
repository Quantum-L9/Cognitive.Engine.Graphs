<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-operationalization-01, lane-spec, l9-ops, domain-pack, currentness]
owner: engine-team
status: active
/L9_META -->

# Lane CEG-PACK-CURRENTNESS

Campaign: L9-DOMAIN-OPERATIONALIZATION-01

Brief-SHA256: a8c07e6c6af00d2ab855af56294b30bca4325c36082a60799a31aa61d27a9ddb

The builder computed this digest from the brief as its session received it, with one final newline.

## Objective

Correct the proposed `l9-ops` pack so that its answers follow
[CEG-DN-D1](../../ceg-domain-neutral-dogfood-12-04-26/DECISION-WORLD-MODEL-OWNERSHIP.md#0-decision). The operator
requested changes to 0.9.0 on 2026-12-31. The new version is 0.10.0-proposed; 0.8.0 stays deployed and untouched.

## Fact status contract v1

This text is the contract a reader pins. It covers `capability_providers` and `repository_references`.

A fact is what one match direction asks about: a repository provides a capability (`PROVIDES`), or a repository
refers to another at one line (one fact on two edges, `DECLARED_IN` and `REFERS_TO`).

| Value | Meaning | What a reader says |
|---|---|---|
| `confirmed` | A live edge is stated by the newest packet applied for the repository. | It holds as of that revision and time. |
| `unconfirmed` | A live edge exists, that packet does not state it, and no retirement is qualified. | It was observed, and the newest packet does not state it, which does not show that it ended: check the source. Never "ended", "removed" or "no longer". |
| `retired` | The evidence was withdrawn by a qualified retirement. | It ended, as shown by the observation published at `withdrawn.version` (seconds since 1970). Never offered as current. |

- **`candidates[].fact_status`** is `{status, facts, truncated}`. Each fact is `{type, object: {label, id}, status,
  evidence_ref}`, and a retired one also has `withdrawn: {version, reason, at}`. `candidates` never holds a row
  whose status is `retired` while withdrawn edges are excluded.
- **Changed while it was read.** A sync can land during the answer. A row that ranked on a live fact and was withdrawn
  in the same read or the next one stays in `candidates` without a status. A candidate that came back too late to
  be ranked is in neither list. `fact_status_gaps` names both: not known, ask again.
- **`retired_candidates`** is `{rows: [{candidate: {<id>}, fact_status}], truncated}`: every candidate whose asked
  facts are all retired. A candidate is in one of the two lists, never in both.
- **Best fact.** With `truncated: false` a row's status equals the status of its best fact, in the order confirmed,
  unconfirmed, retired. A row that contradicts its own whole list is malformed, and readers refuse it. With
  `truncated: true` the row's status still holds; the list is only shorter.
- **References.** `DECLARED_IN` decides and `REFERS_TO` never disagrees: both are listed with the one joint status,
  the weaker of the two edges. A stop between the two withdrawals, in either order, already reads as `retired`, and
  a returning reference is confirmed only when both edges are live again. The object of `DECLARED_IN` is the
  repository that declares the reference.
- **References of one file to one repository are told apart by their order,** not by their line. When the first of two
  ends, the second one's record is retired and the first one's shows the line that remains. The number of references
  is right; a retired record can show a line that is still there.
- **Absent means not known.** A missing `fact_status` or `retired_candidates` is never `confirmed`.
  `fact_status_gaps`, when present, lists what could not be read: `retired_candidates`, or a candidate's id.
- **No score says which facts are confirmed, with one exception.** `capability_breadth` counts confirmed capabilities.
  With none it is 0.0 with `dimension_known.capability_breadth: false`, which means not known.
- **`current_statement`** of `repository_references` is gone in 0.10.0. A reader accepts answers with and without it.
  With 0.8.0 its 0 still means `unconfirmed`. With 0.10.0 and the status setting off, an answer says nothing about
  currentness.

### The accepted vector

A run of `tools/lower_topology_packets.py --reconcile` writes `accepted.jsonl`: every evidence row that is live
after the run and what it was last seen under. The feed that sends the runs keeps the whole output directory of the
last run and passes it as `--previous`. It lives outside the graph, so it can be missing, old or another graph's:

- Missing: nothing earlier is known, so nothing is superseded or retired. Facts stay unconfirmed.
- Older: it can withdraw only evidence of the packets it names. A later sighting has an edge of its own, which stays.
- Foreign: the evidence it names is not in the graph, and the engine changes nothing.

A run is sent to its end, or sent again in full, before the next is lowered. If the last run may have stopped, leave
out `--previous-complete`, and its withdrawals are sent again.

### Known readers

| Reader | Does this break it? |
|---|---|
| Cursor-Governance `ops/autonomy/topology_ceg.py` `ask`, `verify` | No. Until it reads the field it shows no status. |
| Cursor-Governance `ops/autonomy/topology_ceg.py` `dependents` | No. Its group for references no longer stated must be described as unconfirmed. |
| Cursor-Governance `ops/autonomy/topology_ceg.py` `feed` | No. It does not use `--reconcile` and keeps no earlier run, so it retires nothing until both change. |
| The hosted organization tools of L9 Ops | No. Provider answers pass new keys through; reference answers drop them until changed. |
| EIE's `l9-ops` cartridge fixture | No. It pins its own copy of an earlier pack and reads no score. If `SYNC_PROVENANCE_PRECEDENCE_ENABLED` is ever on, its Repository rows must carry `sync_version`. |

## Acceptance criteria

Graph tests are in `tests/integration/test_l9_ops_currentness.py` (G) and `test_l9_ops_currentness_isolation.py` (I);
lowering tests in `tests/unit/test_reconcile_topology_packets.py` (L); `tests/unit/test_fact_status.py` (U).

| # | Criterion | Where it is shown | Broken variant that fails it |
|---|---|---|---|
| 1 | Three states in one answer, none in the score | G `test_one_answer_tells_the_three_states_apart...`, `test_a_reference_has_the_same_three_states` | 0.9.0's threshold; "live means confirmed" |
| 2 | An unqualified omission retires nothing and the repository is still answered | G `test_no_unqualified_omission_retires...`; L `test_an_unqualified_absence_retires_nothing` (11 cases), `test_a_broken_evidence_chain...`, `test_what_the_packet_still_states...`, `test_a_fact_last_stated_in_a_refused_form...` | 0.9.0's threshold; "absence is retirement" |
| 3 | A qualified omission retires exactly that fact, its observation readable, its history kept | G `test_a_qualified_omission...`; L `test_a_complete_comparable_newer_observation...` | "unconfirmed not carried" for the later complete run |
| 4 | A returned fact is confirmed again, also in the first packet again | G `test_a_fact_that_returns_is_confirmed_again` | assertions without a version |
| 5 | A late older run and a repeated run change nothing | G `test_an_older_run_sent_late...`, `test_without_the_guard...` | assertions without a version; the guard off |
| 6 | A stop after each batch leaves no wrong state and the next run repairs it | G `test_a_run_that_stops_after_any_batch...`, `test_the_next_run_alone_settles...`, `test_a_stop_between_the_two_edges...` | the repository row before its evidence; the stopped run's withdrawals forgotten |
| 7 | Breadth is the number of confirmed capabilities; every score that moves is named | G `test_breadth_counts...`, `test_every_score_that_moves_against_the_deployed_pack` | 0.9.0's breadth |
| 8 | PlasticOS is equal with the settings on; 0.8.0 answers as today | I (both writers); `tests/integration/test_l9_ops_second_load.py` against the signed bytes | none: two differences outside answers are listed below |
| 9 | No constraint and no threshold | `tests/unit/test_l9_ops_value_provenance.py` `test_the_pack_carries_currentness_in_no_threshold...` | |
| 10 | The contract is written down | this file | |
| 11 | The review packet | `PACK-REVIEW-0.10.0.md`, one folder up | |

**Criterion 8 is met for answers, scores and order, and with two stated differences elsewhere.** With
`RELATIONSHIP_WITHDRAWAL_ENABLED` on, the reply to a PlasticOS trade sync gains `relationship_ack_schema` and
`relationship_rows`, and an edge created by a verified writer stores `_asserted_by`. Both are the withdrawal
contract's own, from before this lane. Everything else stored is equal.

## Decisions

- **The rule is Topology's** (ADR-0041 gate 1, ADR-0078), applied per extractor family. The family comes from the
  evidence: extractor and source packet, to the coverage record, to exactly one family. Anything else is refused.
- **Still stated is not absent.** A fact the packet states and the lowering refuses (a conflict, a target nobody
  describes) is unconfirmed. It was present then, under a coverage that is not tied to it, so nothing retires it until
  it is lowered again.
- **An absence first seen in a partial run stays open** and is judged by the next complete one.
- **The status channel is new in `engine/`** (CTO answer DOM-B40), because no existing one names a retired candidate.
  It names the pack's own gate, so status and gate ask one question.
- **The stale-row guard is per endpoint** (CTO answer DOM-B40). The existing comparison ran only under
  `SYNC_PROVENANCE_PRECEDENCE_ENABLED`, which would change PlasticOS.
- **`engine/sync/idea_portfolio.py` is not reused.** Its state node carries another product's meaning (ADR-112).
- **Repaired on the way:** `--previous` stopped with a `KeyError` on any superseded reference edge.

## Tests of 0.9.0 that this lane replaces

| Test | Now |
|---|---|
| `test_a_provider_that_ended_is_not_named` | `test_a_provider_the_newest_packet_omits_is_still_named`, and the criteria above |
| `test_a_repository_with_no_packet_is_still_named` | `test_a_repository_with_no_packet_is_named_with_an_unknown_breadth` |
| `test_pack_is_the_proposed_0_9_0` | `test_pack_is_the_proposed_0_10_0` |
| `test_repository_governs_exactly_revision_and_packet_id`, one assertion | The Repository node now declares `sync_version` |
| `test_committed_lowering_rows_are_still_admitted`, precedence on | Rows must then carry a version |

## Known limits

- Published packets carry no coverage yet, so every real omission is unconfirmed.
- A file moved into the excluded area while another excluded file is deleted leaves the count equal (ADR-0078).
- An older run that was never sent before adds its facts as unconfirmed when it is sent late. The lowering refuses a
  publication older than its `--previous`; the graph cannot.
- `contracts/payloads/match-response.schema.yaml` names the new keys. `engine/models/payloads.py`, the model of the draft
  envelope, does not and is outside this lane's paths.

## Not in this lane

Approval, declaration for staging or production, settings in production, release, deployment, and any change to Meta,
Topology or the feed.
