<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, domain-pack, review-packet]
owner: engine-team
status: active
/L9_META -->

# Review packet: L9 operational pack 0.9.0-reviewed

> **Do not approve this digest.** The operator requested changes to 0.9.0 on 2026-12-31. It is replaced by
> [0.10.0](PACK-REVIEW-0.10.0.md). This file stays as the record.

**Not approved yet.** An agent prepared this packet. It is not a review.

The question is whether to approve these exact bytes as the next L9 domain pack. Until you do, staging and
production keep serving 0.8.0, and nothing in this change touches them.

| | |
|---|---|
| Pack | `l9-ops` 0.9.0-reviewed |
| **sha256 to approve** | **`675666f53cd919ba0493d14a858926713b1c902705f4f85386f2355246d8b9b7`** |
| Source | `tests/fixtures/design_packs/l9-ops/spec.yaml`, sha256 `c4e39fb0eb794980fbc65e3f6614cef5a3e0a4fdb253f7881d428d7145d354a7`, with two lines changed: the version, and the comment that forbids this relabelling |
| Would replace | 0.8.0-reviewed, sha256 `0b5d5db2b455cb30efee5079b837d00379d5f510356a268a8c7b7017a85731c1`, signed and served by CEG 2.8.0 |

Reproduce the digest from a clone of this repository, at any commit whose source file has the sha256
above:

```bash
sed -e 's/^  version: 0\.9\.0-proposed$/  version: 0.9.0-reviewed/' \
    -e 's/^# "-proposed" is deliberate and must not be relabelled reviewed\/production\.$/# "-reviewed" means a named reviewer approved these exact bytes; see its receipt./' \
    tests/fixtures/design_packs/l9-ops/spec.yaml | sha256sum
```

## What changed

One answer: "Which repositories provide a kind of capability?"

- **Before (0.8.0).** A repository that stopped providing the capability was still named. The question never
  looked at the repository's newest Topology Packet.
- **Now (0.9.0).** A repository is named only if its newest packet states a capability of the kind you ask
  for. If a later packet states it again, the repository is named again.

Nothing is deleted. The old fact stays in the graph with the packet it came from; only the answer leaves it
out. No kind of record, link, property, feed or question was added or removed, and who can read what is as in
the [0.8.0 packet](PACK-REVIEW-0.8.0.md). The other two questions are unchanged.

## What stays the same

A repository whose newest packet still states the capability gets the same place, score and counts as in
0.8.0. The whole answer carries one extra diagnostic entry, `pareto.arbitration`, which says that a rule
can now refuse a repository. It names no repository and changes no score.

## What to check

1. **"Not stated" is read as "no longer provides".** If a packet misses a capability that the code still has,
   the repository drops out of the answer until a later packet states it. The rule for references already
   works on the same reading, but it marks the entry as not current where this one leaves the repository out.
2. **The count of a named repository can still include ended capabilities.** Half of the score is how many
   capabilities a repository provides, of any kind. For a repository that is still named, that count includes
   the ones it has stopped providing, as in 0.8.0. It can move a repository up the list; it cannot bring back
   one that ended. Changing it would change scores you approved, so it is left for your decision.
3. A repository with no recorded packet has nothing to compare and is named as before. The Topology feed
   always records one.

## Checked by machine

- Complete admission passes for the proposed bytes and, with review required, for the bytes to approve.
- On a Neo4j Enterprise container: two packets of one repository were loaded, the newer without the
  capability. 0.9.0 leaves the repository out; the same test on the signed 0.8.0 bytes fails, because 0.8.0
  still names it. Another repository with the same capability stays. No weight a caller sends brings the ended
  one back.
- On the same container, two loads of the shape of real publications, in which no capability ended: 14
  rows over three kinds, equal in 0.9.0 and in the deployed 0.8.0 bytes, scores included.
- The deployed 0.8.0 pack in `.l9/deployment.yaml` is unchanged, in staging and in production.

None of this is a live result. No deployed CEG has served 0.9.0.

## How to approve

Post this on the pull request that carries this file, from your own GitHub account. The comment's
link becomes the approval reference in the receipt.

```text
I have personally reviewed the L9 operational pack 0.9.0-reviewed, sha256
675666f53cd919ba0493d14a858926713b1c902705f4f85386f2355246d8b9b7.
I approve these exact bytes for staging, then production.
Reviewer: <full name>
```

Approving releases nothing. Declaring the pack for staging, and later for production, is a separate change
and a separate release.
