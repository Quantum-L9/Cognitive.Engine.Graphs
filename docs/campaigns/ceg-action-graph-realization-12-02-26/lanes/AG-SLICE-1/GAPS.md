<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-action-graph-realization, gaps, ag-slice-1]
owner: engine-team
status: active
/L9_META -->

# AG-SLICE-1 — engine gap register

**No engine change is required by this slice.** Every acceptance row A01–A16 is
demonstrated by the revised fixture and existing CEG mechanisms (see `EVIDENCE.md`),
so no entry of the form *required behavior → current source behavior → failing
counterexample → owner → smallest change → acceptance row* exists.

Considered and not recorded as gaps, with the reason:

| Candidate | Why it is not a gap for A01–A16 |
|---|---|
| Taxonomy sync never removes a previous link (`engine/sync/generator.py` `_taxonomy_clauses`) | Declared additive contract. The fixture's identity contract (context in `action_id`) prevents re-pointing, and the `context_property` gate plus scoring guard make a stale edge inert (`test_a04_a08_identity_violating_update_leaves_stale_edge_that_cannot_lend_context`). |
| A traversal gate's `t` and the scoring alias `ctx` are separate variables (CTO-PACK §4) | Closed in configuration: the scoring guard compares `ctx.context_id` to both `$context_id` and `candidate.context_id` (`test_a08_high_value_decoy_context_cannot_raise_a_requested_context_candidate`, counter-witness included). |
| Zero-utility tie breaks on `action_id ASC`, so abstention need not win at U=0 | CTO-PACK §5: the tie rule is recorded, and a prefer-abstain rule is domain/RevOps policy, not a core special case (`test_a14_abstention_beats_negative_utility_and_zero_ties_follow_identity`). |
| Empty `evidence_refs`, fresh `query_id`, absent exclusion reasons | AG-04 rows (A17–A20), outside this lane; recorded under "AG-04 observations" in `EVIDENCE.md`. |
