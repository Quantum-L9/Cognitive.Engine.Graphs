<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [plasticos, domain-pack, review-packet]
owner: engine-team
status: active
/L9_META -->

# Review packet: PlasticOS matching pack 1.10.0-reviewed

**Approved on 25 December 2026** by GitHub account `cryptoxdog`, in
[this comment on #880](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/pull/880#issuecomment-8077253484).
The comment left the name line unfilled; the receipt names the account and its owner.

The question was whether to approve these exact bytes as the rules production matches buyers with. An
agent prepared this packet. It is not a review.

| | |
|---|---|
| Pack | `plasticos` 1.10.0-reviewed |
| **sha256 to approve** | **`efa76cc3913cbf600753e112424519d82a19cd8d05587fbfae8d31ea338e510d`** |
| Source | [spec.yaml at c9cfe2e0](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/blob/c9cfe2e0/tests/fixtures/design_packs/plasticos/spec.yaml), with only the version line changed to `1.10.0-reviewed` |
| Replaces | nothing: production has no pack yet |
| Pull request that made it | [#880](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/pull/880) |

Reproduce the digest from a clone of this repository:

```bash
git show c9cfe2e0:tests/fixtures/design_packs/plasticos/spec.yaml \
  | sed 's/^  version: 1\.10\.0$/  version: 1.10.0-reviewed/' | sha256sum
```

## Who is a possible buyer

A facility is left out when any of these fails. "Unknown" is what happens when the facility's data
is blank.

| Rule | Unknown |
|---|---|
| One buying line takes the load's polymer, and that line states a form | left out |
| That same line takes the load's form, melt flow and density | a blank range is no limit |
| The facility accepts at least the load's contamination | stays in |
| The facility is food-grade certified, when the load needs it | stays in |
| The facility is within the distance the load's weight allows | stays in |
| The facility is not on an exclusion | stays in |

Distance limits: 12,000 lb, 200 miles; 20,000 lb, 300 miles; 40,000 lb, 500 miles. Weights in between
are interpolated. A load without a weight or without coordinates has no distance limit.

## How buyers are ranked

| Factor | Weight |
|---|---|
| Distance | 0.25 |
| Credit | 0.15 |
| Rate | 0.15 |
| Price | 0.15 |
| Contamination tolerance | 0.10 |
| Community | 0.10 |
| Recency | 0.10 |

## What 1.10.0 changes from 1.9.0

1. A buyer that tolerates more contamination ranks higher: full score from 10 percent up, less below.
2. A buyer with no stated tolerance counts as tolerant and gets the full score.
3. Some descriptions are corrected. Nothing else changes.

Points 1 and 2 are the founder's decision of 24 December 2026, recorded in #880.

## What to check

1. Are the distance limits right for your freight?
2. Is it right that a buyer with a blank contamination tolerance gets the full score, and so ranks
   above one that stated 2 percent?
3. Is it right that unknown food-grade certification keeps a buyer in the list?
4. Odoo sends no credit, rate, price or last-trade date for a facility today, and no community. The
   first four score zero for every buyer and community scores the same for all, so distance and
   contamination tolerance decide the order. The highest score a buyer can reach now is 0.40.

## Checked by machine

- The engine in production (v2.6.0) admits the pack in full, with review required.
- `engine/`, `chassis/` and `tools/` are the same in v2.6.0 and c9cfe2e0.
- Run on 25 December 2026: the v2.6.0 engine, these bytes, the Neo4j image production uses, and
  production's safety settings. Seven made-up facilities were synced. The match returned the three right
  buyers in order: tolerant 0.40, blank tolerance 0.40, strict 0.32. It left out the wrong polymer, the
  wrong melt flow, the buyer too strict for the load, and one in Los Angeles for a load near
  Philadelphia. A request for another tenant was refused.
- This proves the pack and the engine work together. It is not a match on real buyers.

## How to approve

Post this on [#880](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/pull/880) from your own
GitHub account. The comment's link becomes the approval reference in the receipt.

```text
I have personally reviewed the PlasticOS pack 1.10.0-reviewed, sha256
efa76cc3913cbf600753e112424519d82a19cd8d05587fbfae8d31ea338e510d.
I approve these exact bytes for production matching, with the distance limits on.
Reviewer: <full name>
```

Approving releases nothing. The release is a separate decision.

## After the approval

```bash
git show c9cfe2e0:tests/fixtures/design_packs/plasticos/spec.yaml \
  | sed 's/^  version: 1\.10\.0$/  version: 1.10.0-reviewed/' > <input>/spec.yaml
.venv/bin/python tools/publish_domain_pack.py publish <input>/spec.yaml --root <store> \
  --tenant-id plasticos --reviewed-by '<full name>' --approval-ref '<comment URL>' \
  --reviewed-input-sha256 efa76cc3913cbf600753e112424519d82a19cd8d05587fbfae8d31ea338e510d \
  --reviewed-at '<time of the comment>'
.venv/bin/python tools/declare_domain_pack.py --root <store> --tenant-id plasticos
```

Then commit the contract, merge, tag `v2.6.1` and run the release.
