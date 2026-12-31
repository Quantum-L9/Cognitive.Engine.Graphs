<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, l9-ops, subgraph, impact]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-IMP: does the subgraph action answer impact questions?

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01

Brief-SHA256: a1b39d2fbfde82ec7ddfc7e454e52ba5462a08af93b0e8af24bfdbfce6fdabd9

The CTO supplied this digest. The builder did not recompute it.

## Result

Yes for the question it was asked, with limits a reader must know. On `l9-ops` data the bounded `subgraph` action
returns exactly the repositories that depend on a named one, directly or through others, with the hop and the evidence
of every edge. It never shows a withdrawn dependency. It gives no status, so it does not say which of its edges the
newest packet still states. The action stays off by default and is not advertised to Gate. This lane changes no
engine code, flag, pack or grant.

## Acceptance criteria

The tests are in `tests/integration/test_subgraph_l9_ops_impact.py`.

| # | Criterion | Test |
|---|---|---|
| AC-1 | A depends on B, B on C, D is unrelated: from C, inwards, two hops, exactly B and A with hop and `evidence_ref` | `test_a_change_reaches_exactly_the_repositories_that_depend_on_it` |
| AC-2 | The answers are written by hand and a second reading of the fixture agrees | `expected.yaml`; `test_a_second_reading_of_the_fixture_agrees_with_the_hand_written_answer` |
| AC-3 | Hop bound, limits and each value of `truncated`; a cut answer says so | `test_each_bound_cuts_and_is_reported`, `test_no_answer_is_cut_in_silence`; finding F2 |
| AC-4 | Two tenants do not meet, and the flag moves no PlasticOS match or sync answer | `test_two_tenants_do_not_meet_and_the_flag_moves_no_plasticos_answer` |
| AC-5 | A withdrawn dependency is not shown as current | `test_a_withdrawn_dependency_is_not_shown_and_nothing_is_reached_through_it`; findings F1 and F3 |
| AC-6 | Refused with the flag off, and with it on but no `subgraph:read` grant | `test_without_the_flag_or_without_the_grant_the_action_is_refused` |
| AC-7 | What it answers, what it does not, what advertising it needs | this file |

## The data

`tests/fixtures/l9_facts/impact/loads.yaml` states two loads of invented packets. The test builds them as real
bundles, lowers them with `read_index` and `lower` of `tools/lower_topology_packets.py` and syncs them through the
engine. `_walk` reads the same file without the lowering tool or the engine. The pack is read from its path, so the
tests judge the version on main. The lane adds no label, edge type or key:

| Used | Key |
|---|---|
| `Repository`, `RepositoryReference` | `repository_id`, `reference_id` |
| `DEPENDS_ON`, `REFERS_TO`, `DECLARED_IN` | `evidence_ref`, `topology:<packet>/<statement>` |

## Questions it answers today

| Question | Request |
|---|---|
| Which repositories does a change to this one reach? | `DEPENDS_ON`, `in`, up to 3 hops by default |
| What does this repository rest on? | `DEPENDS_ON`, `out` |
| On which evidence does each step stand? | `evidence_ref` of each edge; one dependency may have several |
| Which file and line names it, and is that a use or only a checkout? | `REFERS_TO` and `DECLARED_IN`, `both`, exactly 2 hops |

Do not ask for impact with `DEPENDS_ON` and `both`: from a dependent the walk also goes to everything else that
dependent rests on, and those repositories are not affected.

## Questions it does not answer

- **Is nobody else affected?** A repository that is not in the answer was not observed to depend on this one. That
  does not show that it is independent. `found: false` means that the graph does not hold the subject.
- **Is the dependency still stated?** There is no status (F1).
- **When was it observed, how sure is it, and was it inferred?** An edge carries its type, ends, hop and
  `evidence_ref` only. A returned node carries its own `observed_at`, not the edge's.
- **Which capability of this repository does the dependent use?** `DEPENDS_ON` joins repositories, not capabilities.
- **Will it break, and how badly?** The graph holds that a dependency exists, not whether a change is compatible.
- **What lies beyond the hop bound?** See F2.

Questions about capabilities (`PROVIDES`) and Plan nodes (`RELIES_ON`) can be asked, but this lane did not test them.

## Findings

Each went to the CTO as a question. The words follow fact status contract v1 of campaign
L9-DOMAIN-OPERATIONALIZATION-01, which was not merged when this was written.

**F1. An unconfirmed dependency looks like a confirmed one.** `app`'s newest packet does not state its dependency on
`lib`. Nothing shows that it ended, so the edge is live and is returned, with no sign of the difference. Asked
inwards, a reader can find it: the packet named in `evidence_ref` is not the `packet_id` of the node the edge starts
at (`test_a_dependency_the_newest_packet_does_not_state_can_be_told_from_one_it_states`). Asked outwards, the reader
cannot do this for the subject's own edges, because `subject` returns no properties.

**F2. `truncated` does not speak of the hop bound.** With one hop from `core` the answer is `lib`, all three values
are false, and `app` is one hop further. The sign is a node whose `hop` equals `limits.max_hops`: more may follow.
The sweep in the test (four subjects, every direction and hop bound, limits 1 to 6) never found that sign missing.

**F3. A reference whose withdrawal stopped half way is still shown.** A reference is one fact on two edges, and
contract v1 calls it retired as soon as either is withdrawn. The action reads each edge alone: with only
`DECLARED_IN` withdrawn, the reference is still returned over `REFERS_TO`, and only `withdrawn_skipped` rises. This
was observed in a trial run on the fixture and is not held by a committed test. It concerns references, not
`DEPENDS_ON`.

Every repeated statement under a new packet adds an edge until the older one is withdrawn, and each counts towards
`limit`. A graph that is refreshed often without withdrawals is cut earlier. The cut is reported.

## Before a decision to advertise it

1. A decision on F1: a status per edge, or at least the subject's properties. F3 belongs to the same decision.
2. A decision on F2: the engine says that the hop bound may have cut, or the contract states the rule above.
3. A `subgraph:read` grant in the `l9-ops` pack, by its owner. Outside dev, local and test nothing grants it today.
4. The two approvals that `docs/FEATURE_GATES.md` "Subgraph read" names, the deployed action allowlist and Gate, and
   published payload contracts; both are marked draft.
5. The cost on the real graph. This fixture is small and measures nothing.
6. A reader that says "not observed" for a repository that is missing from the answer.

## Evidence

The builder ran the file on Neo4j 5.18 Enterprise in its container: 11 passed, on main at `974f13ed` with pack
0.9.0-proposed, and on the head of pull request 938 with pack 0.10.0-proposed. Eight changes to a scratch copy of the
engine each failed at least one test: withdrawn edges shown, each value of `truncated` silenced, direction swapped, one
hop too few, flag ignored, grant ignored.

## Not in this lane

Any change to the engine, the pack, the lowering tool, a flag, a grant, Gate or a deployment. Real data was not read.
