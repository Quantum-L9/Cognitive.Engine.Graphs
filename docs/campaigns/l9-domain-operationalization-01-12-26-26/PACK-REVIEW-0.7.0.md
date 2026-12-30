<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, domain-pack, review-packet]
owner: engine-team
status: active
/L9_META -->

# Review packet: L9 operational pack 0.7.0-reviewed

**Not approved yet.** An agent prepared this packet. It is not a review.

The question is whether to approve these exact bytes as the L9 domain that staging and then
production serve.

| | |
|---|---|
| Pack | `l9-ops` 0.7.0-reviewed |
| **sha256 to approve** | **`deb3cb42b5bdc15b5146a2ae0dd2339dc568a45b8e7513f5d31e6ae03f38a688`** |
| Source | `tests/fixtures/design_packs/l9-ops/spec.yaml`, sha256 `ff4e01de74bdce9a3d80f88360acc9279aa3fd5841c39192529176c6db6b031c`, with two lines changed: the version, and the comment that forbade this relabelling |
| Replaces | the 0.5.0 and 0.6.0 packets, withdrawn: they held the Plan's text, then its descriptive names. No deployed CEG serves `l9-ops` |

Reproduce the digest from a clone of this repository, at any commit whose source file has the sha256
above:

```bash
sed -e 's/^  version: 0\.7\.0-proposed$/  version: 0.7.0-reviewed/' \
    -e 's/^# "-proposed" is deliberate and must not be relabelled reviewed\/production\.$/# "-reviewed" means a named reviewer approved these exact bytes; see its receipt./' \
    tests/fixtures/design_packs/l9-ops/spec.yaml | sha256sum
```

## What it holds

| Kind | Source |
|---|---|
| Repositories, the capabilities they provide, and their dependencies | accepted Topology Packets |
| The shape of one admitted Strategic Plan revision: which goals, targets, commitments and hypotheses exist, and how they relate | L9 Memory, sent by the Planner after it verifies the revision |

L9 Memory stays the only store of the Plan. Nothing here can admit or change one.

## Who can read what

Anyone holding a Gate key granted `match` on `l9-ops` can read:

- repositories, capabilities and dependencies;
- for each Plan node: an opaque key, whether it is a goal, target, commitment or hypothesis, and three
  counts;
- how those keys relate, which repositories a key relies on, and the revision's own reference and
  Memory's id for its record.

They cannot read a statement, a node's name or a relation's name: none is sent or stored. A key covers
the node's name, kind and full statement, so guessing a name confirms nothing without the exact
statement. Someone who already holds a statement and its name word for word could confirm that pair.

What stays visible is the Plan's shape. How many targets rest on a named repository can be read.

## What it answers

| Question | Counted, with proposed weights |
|---|---|
| Which repositories provide a kind of capability? | capabilities provided 0.5, repositories that depend on it 0.5 |
| Which nodes of one Plan revision unblock the most? | nodes that rely on it 0.5, capabilities of the repositories it relies on 0.25, other nodes relying on the same repositories 0.25 |

A count with nothing recorded is unknown, never zero.

## What to check

1. Is it acceptable that every reader of `l9-ops` sees the Plan's shape, as described above?
2. The weights are proposals. Nobody has compared the order they give with your own.
3. A repository with no Topology Packet is not in the graph, so a Plan link to it is refused by name.

## Checked by machine

- Complete admission passes with review required.
- Both feeds synced and matched against a Neo4j Enterprise container. Marked words and a marked name
  were sent on purpose and appeared in nothing stored, answered or logged. Nothing reached the
  PlasticOS tenant. That is not a live result.
- `tools/validate_domain.py` without `--complete` reports that the weights sum to 2.0. That older
  rule adds the two questions together. Publication uses the per-question rule, which passes.

## How to approve

Post this on the pull request that carries this file, from your own GitHub account. The comment's
link becomes the approval reference in the receipt.

```text
I have personally reviewed the L9 operational pack 0.7.0-reviewed, sha256
deb3cb42b5bdc15b5146a2ae0dd2339dc568a45b8e7513f5d31e6ae03f38a688.
I approve these exact bytes for staging, then production.
Reviewer: <full name>
```

Approving releases nothing. The pack ships in a release after 2.6.2, once staging and production have
separate pack folders.
