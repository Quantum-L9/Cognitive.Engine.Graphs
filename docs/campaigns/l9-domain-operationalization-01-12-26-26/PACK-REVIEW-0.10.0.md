<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, domain-pack, review-packet, currentness]
owner: engine-team
status: active
/L9_META -->

# Review packet: L9 operational pack 0.10.0-reviewed

**Not approved yet.** An agent prepared this packet. It is not a review.

This pack replaces 0.9.0, which you sent back on 2026-12-31. The question is whether to approve these exact
bytes as the next L9 domain pack. Until you do, staging and production keep serving 0.8.0, and nothing in this
change touches them.

## Changed since 2026-12-31, 5:54 PM EST

The pack, its digest and the approval text are the same. Except for the last item, only this page changed:

- **Condition 2 near the end, about the readers.** It said that today's readers refuse a reference with neither a status
  nor the old score part. It now says that they refuse every answer of this pack that contains a reference. The old
  sentence was too mild.
- **The "Readers" line of the proof table.** It pointed to two pull requests. It now says where each one stands and what
  the auditor tested, because both have passed their audit since.
- **Two settings that must stay off.** New, below the table of settings: with either one on, both readers can refuse a
  whole answer.
- **"In short".** It now explains "packet" and "the status leaves the reference score", which were hard to follow.
- **One engine file.** `engine/utils/fact_status.py` (#944) wrote the check for an ended edge by hand and now calls the
  shared one. The query it sends is the same, byte for byte.

## In short

- **What it is for.** L9 asks this graph who provides a capability and what refers to a repository. 0.9.0 dropped a
  repository as soon as one newer packet did not mention the fact. You sent that back. (A packet is the published record
  of what was found in one repository's source at one commit.)
- **What you get.** Every answer says of each fact whether it is confirmed, not confirmed, or ended. Nothing disappears
  without a word, and only a full, comparable, newer reading of the source can end a fact.
- **What you decide.** Whether these bytes are the next pack, and whether the status leaves the reference score:
  whether "confirmed or not" is only written beside a reference and no longer raises its score (decision 1 below).
- **What does not happen yet.** Nothing is deployed or switched on by your approval. No real fact can end today, because
  the packets do not yet say how completely a source was read.
- **What must come first.** The new CEG release and both changed readers. Then this pack.

> **Order matters. The CEG release that contains this change must run in an environment before this pack is declared
> there.** The engine that production serves today, 2.8.0, refuses the pack: `Complete native admission refuses unknown
> top-level keys: ['factstatus']`. In the other order CEG starts, logs that
> refusal and leaves the pack out: every L9 question and every load then fails there. PlasticOS is still served.

| | |
|---|---|
| Pack | `l9-ops` 0.10.0-reviewed |
| **sha256 to approve** | **`e9958eb004287cdd8864798b2b19c1a3bc75f958faec65dd5d8894e8d622be18`** |
| Source | `tests/fixtures/design_packs/l9-ops/spec.yaml`, sha256 `48aac1dafb0da0dcf41be0d85f25d34a7bacff5fd5e00ba2c13a0bc84214c458`, with two lines changed: the version, and the comment that forbids this relabelling |
| Would replace | 0.8.0-reviewed, sha256 `0b5d5db2b455cb30efee5079b837d00379d5f510356a268a8c7b7017a85731c1`, signed and served by CEG 2.8.0 |

Reproduce the digest from a clone of this repository, at any commit whose source file has the sha256 above:

```bash
sed -e 's/^  version: 0\.10\.0-proposed$/  version: 0.10.0-reviewed/' \
    -e 's/^# "-proposed" is deliberate and must not be relabelled reviewed\/production\.$/# "-reviewed" means a named reviewer approved these exact bytes; see its receipt./' \
    tests/fixtures/design_packs/l9-ops/spec.yaml | sha256sum
```

## What changed

The graph answers two questions from Topology's packets: which repositories provide a kind of capability, and what
refers to a repository. Each answer now says what is known about it, in one of three words.

| Status | Meaning |
|---|---|
| `confirmed` | The repository's newest packet states it. |
| `unconfirmed` | It was observed, and the newest packet does not state it. That does not show that it ended. |
| `retired` | A later, complete and comparable reading of the same source no longer finds it. |

- **Nothing disappears silently.** Confirmed and unconfirmed repositories are ranked. A retired one is not, and is
  listed beside the ranking with the time of the reading that showed the end.
- **An omission alone removes nothing.** 0.9.0 read "not stated" as "ended". That is gone.
- **The status is beside the score, not in it.** The threshold of 0.9.0 is gone. The part of the reference score that
  told confirmed from unconfirmed is gone too (your decision 1 below).
- **The breadth score counts confirmed capabilities only.** It no longer includes every capability a repository
  ever had. When none is confirmed the breadth is not known: the answer shows `0.0` with `dimension_known: false`,
  the engine's usual form. Read that 0.0 as "not known", never as "provides none".
- **An older publication that arrives late changes nothing**, and a fact that returns is confirmed again.

No kind of record or link, no feed and no question was added or removed, and who can read what is as in the
[0.8.0 packet](PACK-REVIEW-0.8.0.md). Three record kinds gain one number, the time of their publication.

## Which scores move, and why

One graph, answered by the signed 0.8.0 bytes and by this pack:

| Question | Repository | Score part | 0.8.0 | 0.10.0 | Why |
|---|---|---|---|---|---|
| Who provides it | two capabilities ever, one retired | breadth | 0.5 | 0.3333 | The retired one no longer counts. |
| Who provides it | two capabilities ever, one unconfirmed | breadth | 0.5 | 0.3333 | Only the confirmed one counts. |
| Plan frontier | node relying on the first | capability support | 0.5 | 0.3333 | A withdrawn fact counts nowhere. |

No other score part of these two questions moved. On two loads shaped like real publications, in which no capability
ended, every row, order and score of the provider question equals 0.8.0.

### Decision 1: the status leaves the reference score

This is a change of its own, and you can turn it down. In 0.8.0 the score of a reference had a part named
`current_statement`: 1 when the newest packet still states the reference, 0 when it does not, with weight 0.4. That is
the status inside a score. 0.10.0 removes the part. No other weight changed.

| Two references that differ in nothing else | 0.8.0 | 0.10.0 |
|---|---|---|
| Stated by the newest packet | 0.8 | 0.4, `confirmed` beside it |
| Not stated by it | 0.4 | 0.4, `unconfirmed` beside it |

- **An unconfirmed reference stays in the answer and in the ranking.** In 0.8.0 it came after a comparable confirmed one.
  Now they are equal, and equal ones are listed by their id.
- **While the status setting is off, an answer says nothing about currentness.** 0.8.0 did show it, through this part.
- **On real data no order changed.** The newest published packets, read on 2026-12-31 (29 units, 30 repositories), were
  loaded into a local graph and asked with both packs. All 30 reference questions (152 references) and all 3 provider
  questions gave the same rows in the same order; each reference score was 0.4 lower. That is one load, so every reference
  was confirmed. The order can change once a later packet leaves a reference out.
- If you turn it down, the pack gets a new digest and a new packet.

**Shown, not changed:** the Plan's capability support still counts unconfirmed capabilities. For a node relying on the
second repository it stays 0.5, where confirmed ones alone would give 0.3333. Correcting that would change a score
you did not ask to change.

## What a real retirement still waits for

Today no fact can be retired, only shown as unconfirmed. Three things are missing, and none is in this change:

1. **Coverage in the packets.** Topology must publish packet version 1.4.0, which says how completely each source
   was read. Published packets do not say it yet. Even then it arrives slowly: a commit that already has a packet
   keeps it, so coverage comes only with new commits, repository by repository. **Each repository needs at least two
   such packets** before anything of it can be retired: one that states the fact, and a later one that does not.
2. **A feed that remembers.** The feed must use the new lowering option and keep each run's output for the next one.
   Today it keeps none. If the record is lost, facts stay unconfirmed longer; none is retired wrongly.
3. **The four settings below**, and a CEG release that has them.

What it would cover, measured by the owner of Topology on 2026-12-31 by compiling all 30 published source packets as
1.4.0. This lane did not repeat the measurement.

| Links from a repository or its files to a capability | Count |
|---|---|
| Measured, each leading to exactly one source family | 112 |
| In a family that was read completely, so an end could be shown | 73 |
| Cannot be retired: paths that look like secrets are skipped | 30 |
| Cannot be retired: files that were not parsed | 9 |

The 30 should become usable with the newer form of coverage, which was not tested. The statements behind references
and dependencies were not measured.

## Settings production would need

All are off, and all four must be on for this pack to do what it says. They apply to the whole engine, so PlasticOS gets
them too.

| Setting | Effect on PlasticOS |
|---|---|
| `RELATIONSHIP_WITHDRAWAL_ENABLED` | Answers and scores equal. The reply to a trade-relationship sync gains two keys, and a new trade edge records which system wrote it; from then on only that system can change it. |
| `WITHDRAWN_EDGES_EXCLUDED_ENABLED` | None while no trade has been withdrawn. The scheduled community job then reads its graph by another query form. |
| `SYNC_STALE_ROW_GUARD_ENABLED` | None. It acts only where a pack asks for it, and PlasticOS does not. |
| `MATCH_FACT_STATUS_ENABLED` | None. It acts only where a pack asks for it, and PlasticOS does not. |

Without them the pack still loads and answers on the new release: the breadth correction applies, no status is shown
and nothing is retired. With `MATCH_FACT_STATUS_ENABLED` off a reader sees no status and must say "not known".
A release older than this change does not load the pack at all.

**Two other settings must stay off** until the readers accept rows marked not eligible:
`MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED` and `MATCH_KNOWNNESS_ABSTAIN_ENABLED`. With either one on, CEG can send such
rows, and both readers then refuse the whole answer. Both are off today.

## Checked by machine

On a Neo4j Enterprise container, with made-up packets sent through the real lowering, sync and match. Each line of your
review of 0.9.0, and what proves it. Tests without a file are in `tests/integration/test_l9_ops_currentness.py`.

| Your line | Proved by |
|---|---|
| Three states, and all reach the caller | `test_one_answer_tells_the_three_states_apart_and_the_score_holds_none`, `test_a_reference_has_the_same_three_states`; a change during the read: `tests/integration/test_fact_status_between_reads.py` |
| An omission alone removes nothing | `test_no_unqualified_omission_retires_and_the_repository_is_still_answered`; `test_an_unqualified_absence_retires_nothing` in `tests/unit/test_reconcile_topology_packets.py` |
| Status apart from the score, no threshold | `test_the_pack_carries_currentness_in_no_threshold_and_no_dimension` in `tests/unit/test_l9_ops_value_provenance.py` |
| Breadth counts confirmed capabilities | `test_breadth_counts_the_distinct_confirmed_capabilities`, `test_every_score_that_moves_against_the_deployed_pack` |
| Existing machinery, no second one | `test_the_stale_guard_is_the_endpoints_own` in `tests/unit/test_fact_status.py`; withdrawal itself is the existing contract's |
| Order, interruption, repeat, return | `test_an_older_run_sent_late_and_the_same_run_sent_again_change_nothing`, `test_a_run_that_stops_after_any_batch_leaves_no_wrong_state_and_the_next_repairs_it`, `test_a_fact_that_returns_is_confirmed_again` |
| PlasticOS is not changed | `tests/integration/test_l9_ops_currentness_isolation.py`: equal answers and an equal stored graph, except for the two points in the table above |
| Readers | The response contract names the new keys (`tests/integration/test_fact_status_between_reads.py`). Cursor-Governance #2502 is merged. L9-Ops-MCP #69 passed its audit and waits for you. The auditor had both read 635 recorded answers, and each was read with the right status. |

**Not provable yet: a real retirement.** `test_a_qualified_omission_retires_that_fact_only_and_keeps_its_history` shows it
with made-up packets. No published packet can show it before Topology publishes version 1.4.0.

Eight deliberately broken copies, 0.9.0's rule among them, each failed the tests meant to catch them. The deployed 0.8.0
pack in `.l9/deployment.yaml` is unchanged, in staging and in production.

None of this is a live result. No deployed CEG has served 0.10.0.

## What you are asked to approve

The exact bytes above, for staging and then production, with decision 1. Turning on the settings, releasing CEG and
changing the feed are separate decisions and are not part of this approval.

Before the pack is declared in an environment, two things must be true there:

1. The CEG release that contains this change is running. An older one refuses the pack.
2. Both readers are merged and in use: L9-Ops-MCP #69 and Cursor-Governance #2502. The readers in use
   before them read the score part `current_statement` directly. They refuse every answer of this pack that contains a
   reference, also with the status setting on.

Post this on the pull request that carries this file, from your own GitHub account. The comment's link becomes the
approval reference in the receipt.

```text
I have personally reviewed the L9 operational pack 0.10.0-reviewed, sha256
e9958eb004287cdd8864798b2b19c1a3bc75f958faec65dd5d8894e8d622be18.
I approve these exact bytes for staging, then production.
Reviewer: <full name>
```

Approving releases nothing. Declaring the pack for staging, and later for production, is a separate change and a
separate release.
