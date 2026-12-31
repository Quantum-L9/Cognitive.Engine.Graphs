<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-operationalization-01, lane-spec, l9-ops, subgraph, fact-status, currentness]
owner: engine-team
status: active
/L9_META -->

# Lane CEG-SUBGRAPH-STATUS

Campaign: L9-DOMAIN-OPERATIONALIZATION-01

Brief-SHA256: a8888bfe0c5df22ef83d81250adf20945f8795289cd9130f1ba4d94e11fc24e1

The CTO supplied this digest. The builder did not recompute it.

## Objective

The `subgraph` action follows the currentness rules of `match`
([fact status contract v1](CEG-PACK-CURRENTNESS.md#fact-status-contract-v1)): an unconfirmed fact never looks
confirmed, a retired one is never returned as current, and a cut answer says that it was cut. The action stays off.

## What was reproduced on main (617a89d2)

| Reported | Reproduced |
|---|---|
| An unconfirmed dependency comes back like a confirmed one | Yes. For a subject's own outward edges the answer holds nothing that tells them apart. |
| `truncated` does not speak of the hop bound | Yes. Three dependents of `hub` with one hop, four with two, and every value is false. |
| A reference is returned after its `DECLARED_IN` edge is withdrawn | Yes. Its `REFERS_TO` edge came back, with `withdrawn_skipped` 1. |

## What the answer says now

With `MATCH_FACT_STATUS_ENABLED` on and a pack that declares facts (`factstatus`):

- **`edges[].status`** is `confirmed`, `unconfirmed` or null. It is the status of the fact the edge belongs to, as
  `match` gives it: the best evidence of the fact, and the weaker of the two edges where a fact rests on two. So the
  older of two edges of a confirmed fact is confirmed too. Null means not known: the pack declares no fact for this
  edge, or one of the two edges of the fact is missing.
- **A retired fact is not returned**, and nothing is reached through it, whichever of its two edges was withdrawn first.
  `retired_skipped` counts the live edges left out for this reason. `withdrawn_skipped` keeps its meaning.
- **`hop_bound_cut`** is true when `max_hops` left edges unread that a larger bound would return. It is separate from
  `truncated`, which speaks of `limit`. When `truncated` reports a cut, more can be missing than `hop_bound_cut` shows.

With the setting off, or for a pack that declares no fact, none of these keys is present and every statement is the
one from before. Absent means not known.

**Dependencies have no status yet.** Pack 0.10.0 declares facts for `PROVIDES` and for references, not for `DEPENDS_ON`.
Every `DEPENDS_ON` edge therefore says null, "not known". A status for them needs a pack version that declares them.

## Acceptance criteria

The tests are in `tests/integration/test_subgraph_fact_status.py`. Each broken variant failed the test beside it.

| # | Criterion | Test | Broken variant |
|---|---|---|---|
| 1 | An edge of a declared fact has the status `match` gives it, from both ends | `test_an_edge_says_what_match_says_of_the_same_fact`, `test_two_pieces_of_evidence_for_one_fact_have_its_one_status` | live means confirmed; the edge judged and not the fact |
| 2 | Without a status the caller can tell that it is not known | `test_a_dependency_is_said_to_be_not_known`, `test_a_reference_with_one_edge_only_is_not_known` | not known means unconfirmed |
| 3 | A retired reference is not returned, in either order of its withdrawals | `test_a_reference_is_gone_with_the_first_of_its_two_withdrawals`, `test_a_live_edge_of_a_retired_fact_is_counted_and_takes_no_place` | the retired edge returned; the better of the two edges |
| 4 | The answer says when the hop bound cut it | `test_the_answer_says_when_the_hop_bound_cut_it`, `test_a_retired_fact_beyond_the_bound_is_no_cut` | edges already read counted; retired edges counted |
| 5 | A pack without a declared fact gets the same statements and answer, PlasticOS first | `test_a_pack_without_a_declared_fact_gets_the_same_statements_and_answer` | the setting ignored |
| 6 | The response contract names every new key | every answer in the file is validated against `subgraph-response.schema.yaml` | |

## Decisions

- **No new setting.** `MATCH_FACT_STATUS_ENABLED` already means "report the status of the facts a pack declares". A second
  one could make the two actions disagree about one fact.
- **The rule is the one of #944.** `edge_level` stands in `engine/utils/fact_status.py` beside the expression `match`
  uses and is built from the same parts. Withdrawal is unchanged and there is no second lifecycle.
- **A retired edge is left out before the row cap,** so it takes no place that a current one needs.
- **`hop_bound_cut` needs one more statement,** so a pack without a declared fact does not get it (criterion 5).
- **#941's tests are unchanged in what they assert.** They run with the setting off, where the old limits still hold. The
  two comments that called the limits general now say so.
- **Repaired on the way:** `tests/architecture/test_withdrawn_reader_coverage.py` was red on main since #944, because
  `engine/utils/fact_status.py` wrote the withdrawal predicate itself. It now takes the shared one from
  `engine/utils/withdrawn_edges.py`. The text of the statements is the same.

## Callers of the action

In this repository nothing calls it. `engine/handlers.py` registers it in `ACTION_HANDLERS`, which
`chassis/actions.py` and `chassis/handler_registration.py` read. `engine/auth/capabilities.py` demands an explicit
`subgraph:read` grant. It is not in the checked-in `L9_ALLOWED_ACTIONS` and not advertised to Gate. Callers elsewhere
are a question to the CTO.

## Known limits

- The hops are separate statements. A sync that lands in between can show an edge as it was a moment before.
- Status costs one lookup per edge read, and up to one more statement per hop and one at the end. It was not measured.

## Not in this lane

Turning anything on, granting `subgraph:read`, advertising the action, release, deployment, and any change to the pack.
