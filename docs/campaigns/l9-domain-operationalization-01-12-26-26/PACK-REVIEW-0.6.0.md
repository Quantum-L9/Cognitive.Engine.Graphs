<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, domain-pack, review-packet]
owner: engine-team
status: active
/L9_META -->

# Review packet: L9 operational pack 0.6.0-reviewed

**Withdrawn 2026-12-30. Do not approve these bytes** (sha256 beginning `a3e94159`). They hold no statement
text but do hold each Plan node's reference, and the admitted Plan's references are descriptive names.
[PACK-REVIEW-0.7.0.md](PACK-REVIEW-0.7.0.md) replaces this packet. What follows is kept as the record.

The question is whether to approve these exact bytes as the L9 domain that staging and then
production serve.

| | |
|---|---|
| Pack | `l9-ops` 0.6.0-reviewed |
| **sha256 to approve** | **`a3e941590360499c7de3ab95e60f9e3bb4c834403aaf44be6866174b0b39a5f4`** |
| Source | `tests/fixtures/design_packs/l9-ops/spec.yaml`, sha256 `574017b315095d9362189d3ab6cb06c36f191eb525d8fb452782467988da3fb9`, with two lines changed: the version, and the comment that forbade this relabelling |
| Replaces | the 0.5.0 packet, withdrawn: it stored the Plan's text. No deployed CEG serves `l9-ops` |

Reproduce the digest from a clone of this repository, at any commit whose source file has the sha256
above:

```bash
sed -e 's/^  version: 0\.6\.0-proposed$/  version: 0.6.0-reviewed/' \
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
- for each Plan node: its reference, its kind, a digest of its statement, and three counts.

They cannot read the words of any Plan statement. Those are not stored here. The references are the
Plan's own short names, so a name that says too much would still say it.

## What it answers

| Question | Counted, with proposed weights |
|---|---|
| Which repositories provide a kind of capability? | capabilities provided 0.5, repositories that depend on it 0.5 |
| Which nodes of one Plan revision unblock the most? | nodes that rely on it 0.5, capabilities of the repositories it relies on 0.25, other nodes relying on the same repositories 0.25 |

A count with nothing recorded is unknown, never zero.

## What to check

1. Are the Plan's node references acceptable to every reader of `l9-ops`?
2. The weights are proposals. Nobody has compared the order they give with your own.
3. A repository with no Topology Packet is not in the graph, so a Plan link to it is refused by name.

## Checked by machine

- Complete admission passes with review required.
- Both feeds synced and matched against a Neo4j Enterprise container, the Plan text was sent on
  purpose and could not be read back, and nothing reached the PlasticOS tenant. That is not a live
  result.
- `tools/validate_domain.py` without `--complete` reports that the weights sum to 2.0. That older
  rule adds the two questions together. Publication uses the per-question rule, which passes.

## How to approve

Withdrawn, see the top of this file: no approval is asked for these bytes. The request had been:

Post this on the pull request that carries this file, from your own GitHub account. The comment's
link becomes the approval reference in the receipt.

```text
I have personally reviewed the L9 operational pack 0.6.0-reviewed, sha256
a3e941590360499c7de3ab95e60f9e3bb4c834403aaf44be6866174b0b39a5f4.
I approve these exact bytes for staging, then production.
Reviewer: <full name>
```

Approving releases nothing. The pack ships in a release after 2.6.2, once staging and production have
separate pack folders.
