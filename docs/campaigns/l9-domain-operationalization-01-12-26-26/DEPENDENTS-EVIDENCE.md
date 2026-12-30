<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-ops, topology-packet, evidence]
owner: engine-team
status: active
/L9_META -->

# What depends on this repository: measured

2026-12-30. The question an agent has before it changes a repository, asked for each of the 15 repositories
Topology publishes.

**Not live.** CEG 2.6.2 as released ran in a throwaway stand with Neo4j Enterprise 5.18, unsigned requests
and this pack under a made-up reviewer. The packets are real: Topology's publications 52667710658
(03:02:53Z) and 52659595311 (02:03:23Z).

## What is true

Read from `main` of every repository: git dependencies in `pyproject.toml` and `package.json`, and `uses:`
and `repository:` lines in workflows and actions. That gives 23 dependencies between the 15 published
repositories, and one more from `l9-meta-injector`, which a packet also describes: 24. Constellation.Gate
could not be read here, so the three dependencies the answers attribute to it are not counted either way.

## Result

| | Dependencies found | Wrong ones | Text an agent reads, all 15 | Time, all 15 |
|---|---|---|---|---|
| CEG, pack 0.7.0 | 0 of 24 by name | none | | |
| **CEG, pack 0.8.0** | **22 of 24** | **none** | **about 7,800 tokens** | not measured through Gate |
| Today: `topology_query.py find <name>` | 19 of 24 | none, once an agent has picked the declaring lines out | about 54,000 tokens | 71 s |

`find` prints at most 20 lines per repository, which hides some. It also lists every repository that only
mentions the name: 12 for `l9-ci-core`, where 6 depend on it. Tokens are characters divided by four.

## What CEG misses

| Dependency | Why |
|---|---|
| `l9-ci-core` on `l9-ci-sdk` | stated as a workflow input holding a URL, not as a package, a used workflow or a checkout |
| `l9-ci-core` on `Constellation.Gate` | stated as a dispatch target and a step input |

Topology marks all 18 claims of an action used across repositories as possibly conflicting. None of them
is taken. Every pair they state was found another way.

## How it behaves over time

- The same packets again: nothing created, answers equal.
- A later packet of `l9-conformance` that no longer states its checkout of `l9-state`: the answer still
  lists it, with `current_statement` 0 and its old time. Nothing is withdrawn.
- A repository CEG does not know and one nothing depends on both give an empty answer. A reader must say
  "not observed", never "no dependents".

## Digests

- Lowered run: content `sha256:fb739ae2bad6bf86fb2ac333523a0bc3bbd13ed877a605668fe22baa8e5cea1d`, 36 dependency records, 25 pairs.
- Dependency claims read 55, lowered 37, not lowered 18.
