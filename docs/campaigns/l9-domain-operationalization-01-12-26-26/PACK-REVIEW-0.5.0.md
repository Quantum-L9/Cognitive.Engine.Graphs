<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, domain-pack, review-packet]
owner: engine-team
status: active
/L9_META -->

# Review packet: L9 operational pack 0.5.0-reviewed

**Withdrawn 2026-12-30. Do not approve these bytes.** The pack stores the text of each Strategic Plan
statement, and `match` returns it to every caller Gate grants `match` on `l9-ops`. The Founder asked on
2026-12-30 to protect the Plan's confidentiality. A successor pack that holds no statement text gets its
own packet and its own digest. What follows is kept as the record of what was offered.

The question is whether to approve these exact bytes as the L9 domain that staging and then
production serve.

| | |
|---|---|
| Pack | `l9-ops` 0.5.0-reviewed |
| **sha256 to approve** | **`433102200199242eb0601835b93a94e559683be95baea2003a2ddbca12302cfe`** |
| Source | `tests/fixtures/design_packs/l9-ops/spec.yaml` at `24f651a6` (#886, #888, #890), with two lines changed: the version, and the comment that forbade this relabelling |
| Replaces | nothing: no deployed CEG serves `l9-ops` |

Reproduce the digest from a clone of this repository:

```bash
git show 24f651a6:tests/fixtures/design_packs/l9-ops/spec.yaml \
  | sed -e 's/^  version: 0\.5\.0-proposed$/  version: 0.5.0-reviewed/' \
        -e 's/^# "-proposed" is deliberate and must not be relabelled reviewed\/production\.$/# "-reviewed" means a named reviewer approved these exact bytes; see its receipt./' \
  | sha256sum
```

## What it holds

| Kind | Source |
|---|---|
| Repositories, the capabilities they provide, and their dependencies | accepted Topology Packets |
| One admitted Strategic Plan revision: its goals, targets, commitments and hypotheses, and how they relate | L9 Memory, sent by the Planner after it verifies the revision |

L9 Memory stays the only store of the Plan. Nothing here can admit or change one.

## What it answers

| Question | Counted, with proposed weights |
|---|---|
| Which repositories provide a kind of capability? | capabilities provided 0.5, repositories that depend on it 0.5 |
| Which nodes of one Plan revision unblock the most? | nodes that rely on it 0.5, capabilities of the repositories it relies on 0.25, other nodes relying on the same repositories 0.25 |

A count with nothing recorded is unknown, never zero.

## What to check

1. The Plan's statements will be readable by anyone holding a Gate key granted `match` on `l9-ops`.
   Is that acceptable?
2. The weights are proposals. Nobody has compared the order they give with your own.
3. Nine repositories have no Topology Packet, so a Plan link to one of them is refused by name.

## Checked by machine

- Complete admission passes with review required.
- The pull requests above synced and matched the pack against a Neo4j Enterprise container. That is
  not a live result.
- `tools/validate_domain.py` without `--complete` reports that the weights sum to 2.0. That older
  rule adds the two questions together. Publication uses the per-question rule, which passes.

## How to approve

Withdrawn, see the top of this file: no approval is asked for these bytes. The request had been:

Post this on the pull request that carries this file, from your own GitHub account. The comment's
link becomes the approval reference in the receipt.

```text
I have personally reviewed the L9 operational pack 0.5.0-reviewed, sha256
433102200199242eb0601835b93a94e559683be95baea2003a2ddbca12302cfe.
I approve these exact bytes for staging, then production.
Reviewer: <full name>
```

Approving releases nothing. The pack ships in the release after 2.6.2, because 2.6.2 must run on both
targets first.
