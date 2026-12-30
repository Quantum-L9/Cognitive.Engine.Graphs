<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, evidence, l9-domain-operationalization-01]
owner: engine-team
status: active
/L9_META -->

# Staging qualification of the `l9-ops` domain, 2026-12-30

CEG 2.7.0 with pack `l9-ops` 0.8.0 and Gate 1.6.0, in staging, with the packets Topology had published
at 2026-12-30T17:49:29Z. Private repositories are counted here and not named. Times are UTC.

**Result:** the domain answers its two questions correctly from live data, within the limits below. It is
faster than a search by hand and covers less. Production is a separate decision of the owner.

## What was shown

| Check | Result |
|---|---|
| First load, 19:27 | 29 units, 694 rows, 444 relations created, none refused |
| Second load of the same packets, 19:34 | 0 created |
| `repository_references`, 30 repositories | each equal to the load, 122 of 122 |
| `capability_providers`, 3 kinds | equal to the load: 16, 5 and 5 repositories |
| 90 questions, 8 at a time | all answered in 12.1 s |
| Time of one question, from a hosted session | median 803 ms, p95 889 ms. The engine reports about 110 ms for the largest answer; a new connection alone takes about 640 ms |
| Read key: another tenant, a write, another action | 403 each |
| A foreign key under a known key id | 400 |
| Redeploy of 2.7.0, rollback to 2.6.2, return to 2.7.0 | 40 s and 42 s; all 33 answers byte-equal before and after |
| Backups before the load, after it, around the rollback and after the repaired load | restore-tested; the PlasticOS database stayed at the same transaction throughout |

**After the repair (#922):** the load of 20:56 sent 793 rows of the same packets and created 66 relations, for the
33 references that had been missing; its repeat at 20:59 created 0. All 30 repositories and 155 of 155 references
are equal to the load, the three provider answers and the four refusals are as above, and 90 questions, 8 at a
time, were answered in 11.4 s.

The first question in staging failed: Gate did not hold the public key CEG signs with there. No question
had gone through staging before. The key was added; production was checked and has it.

## Counted from the files, not from the feed

What refers to `l9-ci-core`, read from every workflow and action file on the default branches of the
loaded repositories:

| | In the files | First load | With the repair |
|---|---|---|---|
| Repositories | 14 | 14 | 14 |
| Files | 32 | 32 | 32 |
| Places | 54 | 44 | 54 |
| Named wrongly | | 0 | 0 |

The lowering kept one line per file and kind. The repair (#922) keeps each line; earlier records keep
their identity and the pack is unchanged.

## What a daily load leaves behind

Shown on a real graph by `tests/integration/test_l9_ops_second_load.py`:

- A line, a file or a dependency that the newest packet no longer states is not current any more.
- A repository missing from a load keeps its facts, with the date they were read.
- **Limit.** `capability_providers` compares no packet: a repository that stopped providing a capability is
  still named. The reader's answer says so. The repair needs a new pack revision and its approval.

## A real decision

[`l9-ci-core` #571](https://github.com/Quantum-L9/l9-ci-core/issues/571) asks to move the consumers of the CI
SDK to its newest release and names two. One question (2.7 s) named seven repositories. Read at the source:

- The two named ones were already on the newest release.
- Four others call an SDK workflow that the SDK withdrew from consumers on 2026-10-15. Raising their pin
  would break them. The right action is to remove the call. For CEG that is done (#924).

A session had found the same four by hand the day before, in about 5 minutes, and more: places the graph
does not hold. Nothing had been done with it. So the graph gave the same action in seconds, from a smaller net.
Within the loaded repositories it missed two forms: a uv git source, and a repository URL passed as a
workflow input. Topology does not read either as a dependency.

## What PlasticOS sees of it

- **The same answers.** Its pack is the same bytes and the engine's code did not change. On an isolated stand,
  with Gate 1.6.0, ten answers of CEG 2.7.0 were byte-equal to those of the 2.6.2 image that production runs,
  before, during and after loads and questions of `l9-ops`.
- **One restart per release.** In staging the change of version took about 40 s. After it Gate answers 503
  `no_healthy_node` until its next health probe, up to 20 s.
- **A second database beside its own** in the same Neo4j server. An `l9-ops` key is refused for its tenant.
- **A way back.** The rollback to 2.6.2 and the return were run twice in staging: at 18:39 and 18:44, before the
  first load, and at 19:46 and 19:47, after it. Both databases kept their content; 2.6.2 does not serve
  `l9-ops`.
- **NOT RUN:** a real PlasticOS request through this pair in staging. There is no PlasticOS key there, and test
  data was deliberately not written into its staging database.

## Against a search by hand

The same task for four agents: every place in another repository that calls `l9-ci-core` or checks it out. Two
asked the graph, two used the published search and GitHub code search. Run on the first load, before #922.

| | Graph | Graph | By hand | By hand |
|---|---|---|---|---|
| Places found in the loaded repositories, of 54 | 48 | 48 | 54 | 54 |
| Places found in repositories that are not loaded | 0 | 0 | 32 | 32 |
| Time | 52 s | 78 s | 647 s | 1015 s |
| Tokens, a session's own overhead included | 219,659 | 223,288 | 291,485 | 287,101 |

- The graph gave 44 places; the agents found four more by opening the files it named.
- The 32 further places are in four repositories Topology does not publish. The graph's answer did not say so.
  Since Cursor-Governance #2473 every answer lists the repositories it covers.

The same task again on the repaired load. By then one more call had been added to a loaded repository, at 20:32,
after the packets were published. So there are 55 places in the loaded repositories and 32 in the others.

| | Graph | Graph | Graph, then search | Graph, then search |
|---|---|---|---|---|
| Loaded repositories, of 55 | 55 | 55 | 55 | 55 |
| Other repositories, of 32 | 0 | 0 | 32 | 32 |
| Time | 130 s | 124 s | 630 s | 1196 s |
| Tokens, a session's own overhead included | 242,733 | 240,406 | 257,047 | 291,245 |

- The graph itself gave 54. All four agents found the new call by reading or searching files. **The graph is as old as its
  newest packets**, and each answer carries that time.
- The agents with the graph alone named every repository their answer does not cover, as the answer now asks.
- One of the agents with a search named the right file for 8 of the 32 places, with estimated line numbers.

**What this says:**

- For the repositories it covers, the graph gives the complete list in seconds; an agent that also checks it at the
  source needs about two minutes.
- **For a list that must be complete across the organization, the graph saved no time:** 630 and 1196 s, against 647 and
  1015 s by hand, for the same 32 further places. Nearly all of it goes into the repositories the graph does not hold.
  The gain depends on publishing those, not on the engine.
- One task and two agents for each way. That shows an order of magnitude, not a rate.
