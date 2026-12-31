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

| | |
|---|---|
| Pack | `l9-ops` 0.10.0-reviewed |
| **sha256 to approve** | **`1210317347a7dda8f70164db8d6323d398e8a3cd3404eb6ceebb4c478c7dc59e`** |
| Source | `tests/fixtures/design_packs/l9-ops/spec.yaml`, sha256 `144818498a1a1d67255fbfd2f4ff0206ae945aaaf2f5bf509a57c8e07de5ff03`, with two lines changed: the version, and the comment that forbids this relabelling |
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
- **The status is beside the score, not in it.** The threshold of 0.9.0 is gone, and no score carries the status.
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

No other score part moved. On two loads shaped like real publications, in which no capability ended, every row, order
and score equals 0.8.0. References keep their scores: `current_statement` 0 now reads "unconfirmed".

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

All are off. They apply to the whole engine, so PlasticOS gets them too.

| Setting | Effect on PlasticOS |
|---|---|
| `RELATIONSHIP_WITHDRAWAL_ENABLED` | Answers and scores equal. The reply to a trade-relationship sync gains two keys, and a new trade edge records which system wrote it; from then on only that system can change it. |
| `WITHDRAWN_EDGES_EXCLUDED_ENABLED` | None while no trade has been withdrawn. The scheduled community job then reads its graph by another query form. |
| `SYNC_STALE_ROW_GUARD_ENABLED` | None. It acts only where a pack asks for it, and PlasticOS does not. |
| `MATCH_FACT_STATUS_ENABLED` | None. It acts only where a pack asks for it, and PlasticOS does not. |

Without them the pack still loads and answers: the breadth correction applies, no status is shown and nothing is
retired. A reader must then treat the status as not known. An engine older than this change ignores the new parts
of the pack in the same way.

## Checked by machine

On a Neo4j Enterprise container, with made-up packets sent through the real lowering, sync and match:

- All three states in one answer, for providers and for references, with the score equal when the status is off.
- Seven kinds of unqualified omission retire nothing: an older packet, a source read in part or not at all, another
  policy, another exclusion policy, more excluded files, and an unknown source family.
- A qualified omission retires exactly that fact and keeps its history.
- A run stopped after every single batch leaves no wrong state, and the next run repairs it.
- PlasticOS from empty, in both directions, with the settings off and on: equal answers and an equal stored graph,
  except for the two points in the table. Its existing match and sync tests also pass with the settings on.
- Eight deliberately broken copies, 0.9.0's rule among them, each fail the tests meant to catch them.
- The deployed 0.8.0 pack in `.l9/deployment.yaml` is unchanged, in staging and in production.

None of this is a live result. No deployed CEG has served 0.10.0.

## What you are asked to approve

The exact bytes above, for staging and then production. Turning on the settings, releasing CEG and changing the feed
are separate decisions and are not part of this approval.

Post this on the pull request that carries this file, from your own GitHub account. The comment's link becomes the
approval reference in the receipt.

```text
I have personally reviewed the L9 operational pack 0.10.0-reviewed, sha256
1210317347a7dda8f70164db8d6323d398e8a3cd3404eb6ceebb4c478c7dc59e.
I approve these exact bytes for staging, then production.
Reviewer: <full name>
```

Approving releases nothing. Declaring the pack for staging, and later for production, is a separate change and a
separate release.
