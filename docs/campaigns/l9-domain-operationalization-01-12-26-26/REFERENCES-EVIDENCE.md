<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, topology-packet, evidence]
owner: engine-team
status: active
/L9_META -->

# What refers to this repository: measured

2026-12-30. The question an agent has before it changes a repository, asked for each of the 15 repositories
Topology publishes.

**Not live.** CEG 2.6.2 as released ran in a throwaway stand with Neo4j Enterprise 5.18, unsigned requests
and this pack under a made-up reviewer. The packets are real: Topology's publications 52667710658
(03:02:53Z) and 52659595311 (02:03:23Z).

## What is true

Read from `main` of every repository: git dependencies in `pyproject.toml` and `package.json`, and `uses:`
and `repository:` lines in workflows and actions. That gives 23 links between the 15 published
repositories, and one more from `l9-meta-injector`, which a packet also describes: 24. Constellation.Gate
could not be read here, so the three links the answers attribute to it are not counted either way.

## Result

| | Links found | Wrong ones | Text an agent reads, all 15 | Time, all 15 |
|---|---|---|---|---|
| CEG, pack 0.7.0 | 0 of 24 by name | none | | |
| **CEG, pack 0.8.0** | **22 of 24** | **none** | **about 10,000 tokens** | not measured through Gate |
| Today: `topology_query.py find <name>` | 19 of 24 | none, once an agent has picked the declaring lines out | about 54,000 tokens | 69 s |

Of the 22, 14 are dependencies: a package, a workflow or action that is run, or a checkout whose code a
later step runs. The other 8 are checkouts only. Topology's owner ruled on 2026-12-30 that a checkout shows
a repository is present, not that anything uses it. So CEG says that, draws no `DEPENDS_ON`, and ranks them
lower. They are kept because some are used in a way the packets do not show: CEG's own
`node-seam-acceptance.yml` runs a script from its checkout of Constellation.Gate.

`find` prints at most 20 lines per repository, which hides some. It also lists every repository that only
mentions the name: 12 for `l9-ci-core`, where 6 link to it. Tokens are characters divided by four.

## What CEG misses

| Link | Why |
|---|---|
| `l9-ci-core` to `l9-ci-sdk` | stated only as a workflow input that holds a URL |
| `l9-ci-core` to `Constellation.Gate` | stated only as a dispatch target and a step input; dispatching is orchestration, not use |

Both, and the 18 claims of an action used across repositories that are marked as possibly conflicting, are
Topology's and Meta's to improve, and their owner has them. None of the 18 is taken; every pair they state
was found another way.

## Who decided what

- Topology owns what a claim means. Its owner confirmed the packages, workflows and actions, and corrected
  the checkout.
- The join over separately published repositories, by exact name, is CEG's. Topology will not do it.

## How it behaves over time

- The same packets again: nothing created, answers equal.
- A later packet of `l9-conformance` that no longer states its use of `l9-state`: the answer still lists it,
  with `current_statement` 0 and its old time. Nothing is withdrawn.
- A repository CEG does not know and one nothing refers to both give an empty answer. A reader must say
  "not observed", never "none".

## Digests

- Lowered run: content `sha256:f84933f5cb9912b40ad41caef1f4a9e3915d23b9ed5af208f08001e3966721bb`, 45 reference records, 25 pairs, 30 `DEPENDS_ON` rows.
- Claims of the listed predicates read 67, lowered 49, not lowered 18.
