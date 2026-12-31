<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, l9-interventions, domain-pack]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-ITV: interventions as a design pack of their own

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01

Brief-SHA256: e01bd69c41418113bc32e41c4c782688eec15d9b9e16630e3b7269eb005e1a46

## Objective

Keep what is useful of the old test pack `l9-org-r` in a separate design pack, [`l9-interventions`](../../../../tests/fixtures/design_packs/l9-interventions/spec.yaml) 0.1.0-proposed, so that a later trial can use it. This lane ranks nothing real and measures nothing.

**No benefit is claimed.** The trial of `l9-org-r` found [no demonstrated leverage](../../ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4R-RESULT.md). That result stands; nothing here rescores it. The order the pack returns is a calculation over stated facts with proposed weights. Whether it is of use to anyone is unproven.

## What the pack asks

| Direction | Asks |
|---|---|
| `executable_now` | which stated interventions serve this objective and need no decision that is still undecided |
| `strategic_unblock` | the same without the question about decisions |

"No intervention" is a statement like any other, of kind `no_intervention`.

## The one large change: statements instead of overwritten properties

`l9-org-r` keeps `decided`, `finding_state`, `readiness` and `estimated_effort` as node properties. A row that arrives late overwrites them, so an older statement would reopen a finding. Here every statement is an immutable node or edge with its time, and the newest one counts. Load order and repeats therefore change nothing.

- **A proposal is one `InterventionStatement`, complete in itself.** A later one replaces it as a whole. What it leaves out is not carried over. The key covers the content, so another content is another node.
- **A proposal says how many edges belong to it.** While the graph holds another number, its decisions count as undecided and its reach is missing. The link to its `Intervention` is loaded last, so a stopped load leaves the earlier proposal in force.
- **Two contradicting statements of one time are not resolved.** A finding then has no known state and the reach over it is missing; a decision counts as undecided. Two proposals of one time are both shown, and neither is in `executable_now`.
- **Only a live, affirmed edge with a readable time states anything.** An edge that was withdrawn or that denies is skipped; a denial is not read as a statement of the opposite. `sync` refuses a row whose time cannot be read or has no offset, with its whole batch, so it never counts as decided. If such a time were stored another way, a `decided` without a time would not count, and an `undecided` without one would count against every `decided`. Times are compared as instants, not as text.
- **The decision gate became a hard limit** on `decisions_decided`, because the engine's exclusion gate compares one stored value and cannot ask for the newest statement. The dimension has weight 0 and adds nothing to a score.

## What became of every part of `l9-org-r`

`tests/unit/test_l9_interventions_pack.py` compares this table with that pack.

| Part | Became | Reason |
|---|---|---|
| `direction executable_now`, `direction strategic_unblock` | harvested | The two questions. |
| `node Intervention` | changed | Now identity only. The candidate is its dated `InterventionStatement`. |
| `property Intervention.intervention_id`, `property Intervention.intervention_kind` | harvested | Also on the statement, where an answer shows them. |
| `property Intervention.objective_id` | left out | The edge to the objective says it; one fact is stored once. |
| `property Intervention.readiness`, `property Intervention.estimated_effort` | changed | On the statement, so a later one does not overwrite an earlier one. |
| `property Intervention.reach_modelled` | changed | `reach_links`: a number instead of a yes, so a reach that is loaded in part is noticed. |
| `property Intervention.reach_modelled_ref`, `property Intervention.reach_evidence_ref` | left out | The statement has one record, `record_evidence_ref`; the reach also cites its edges. |
| `property Intervention.record_evidence_ref` | changed | Now required: a score without a source is not accepted. |
| `node Objective`, `property Objective.objective_id`, `node Finding`, `property Finding.finding_id`, `property Decision.decision_id` | harvested | What is asked about, what stands in the way, and the keys. |
| `property Objective.statement` | left out | Free text that an answer would show to every reader and that a later row would overwrite. |
| `property Finding.finding_state` | changed | The edges `FINDING_STATED_OPEN` and `FINDING_STATED_CLOSED`, each with time and evidence. |
| `node Decision` | changed | `DecisionReference`: an opaque key. The decision belongs to L9 Memory. |
| `property Decision.decided` | changed | The edges `DECISION_STATED_DECIDED` and `DECISION_STATED_UNDECIDED`. With no statement it is undecided. |
| `node Capability`, `property Capability.capability_id` | harvested | Identity only; what a capability is belongs to its producer. |
| `property Capability.readiness_state` | left out | Nothing read it, and a later row would overwrite it. |
| `node Repository`, `property Repository.repository_id`, `property Repository.revision` | left out | Neither question reads a repository, and `l9-ops` has them. |
| `node Contract`, `property Contract.contract_id`, `property Contract.contract_version` | left out | Neither question reads a contract. |
| `property Intervention.source_class`, `property Objective.source_class`, `property Repository.source_class`, `property Capability.source_class`, `property Contract.source_class`, `property Finding.source_class`, `property Decision.source_class` | left out | Nothing read it. Each edge says how it is known in `assertion_status`. |
| `property Intervention.record_ref`, `property Objective.record_ref`, `property Repository.record_ref`, `property Capability.record_ref`, `property Contract.record_ref`, `property Finding.record_ref`, `property Decision.record_ref` | left out | A later row would overwrite it. Each edge carries its own `evidence_ref` and `source_ref`. |
| `edge ADVANCES` | changed | `INTERVENTION_SERVES_OBJECTIVE`. `l9-ops` uses the old name between plan nodes. |
| `edge REQUIRES_DECISION`, `edge BLOCKS` | changed | `INTERVENTION_NEEDS_DECISION`, `FINDING_BLOCKS_CAPABILITY`: the name says its subject. |
| `edge RESOLVES`, `edge DELIVERS` | changed | `INTERVENTION_ADDRESSES_FINDING`, `INTERVENTION_PROPOSES_CAPABILITY`: an intention, not a result. |
| `edge DEPENDS_ON` | changed | `CAPABILITY_NEEDS_CAPABILITY`. `l9-ops` uses the old name between repositories. |
| `edge PROVIDES`, `edge DECLARES`, `edge CONCERNS`, `edge OWNED_BY`, `edge GOVERNED_BY` | left out | Each leads to or from a repository or a contract, which are left out. |
| `gate advances_objective` | changed | `serves_objective`, over the renamed edge. |
| `gate objective_property` | left out | It repeated the gate before it on the property that is left out. |
| `gate required_decisions_decided` | changed | The hard limit described above. An answer no longer names the decision that kept a row out. |
| `dimension downstream_reach` | changed | The same count, n/(n+2). Also missing when a finding's state, or what it blocks, is not known. |
| `dimension readiness`, `dimension effort_efficiency` | harvested | The same calculation over the statement's values. |

## Missing values need settings of the engine

With the engine's defaults a missing value is marked in `dimension_known`, but it adds nothing to the sum, so in the **order** it has the effect of a zero. The pack cannot change that. With `match_knownness_abstain_enabled` on and `match_knownness_max_unknown_weight` at 0, a row with any missing value stays in the answer, has no rank and says `insufficient_evidence`. `match_consumer_knownness_missing_evidence_enabled` names the missing values. A score names its sources with `match_dimension_evidence_edges_enabled`. All of them exist and are off by default. AC-4 and AC-6 hold with them on, and the tests turn them on.

## Acceptance criteria

G is `tests/integration/test_l9_interventions.py`, on Neo4j Enterprise; U is `tests/unit/test_l9_interventions_pack.py`.

| # | Shown in |
|---|---|
| AC-1 | G `test_an_undecided_decision_keeps...`, `test_a_decision_counts_only...` |
| AC-2 | U `test_the_older_packs_keep_their_bytes` |
| AC-3 | the table above; U `test_the_lane_document_accounts...`, `test_what_is_called_left_out...` |
| AC-4 | G `test_a_missing_value_is_named...`, `test_no_intervention_stays_a_candidate...` |
| AC-5 | G `test_an_open_finding_blocks...`, `test_any_order_and_any_repeat...`, `test_a_later_proposal_replaces...`, `test_an_edge_that_is_denied...`, `test_times_are_compared...` |
| AC-6 | G `test_every_score_names...`; U `test_no_name_or_text_of_the_pack_advises...` |
| AC-7 | G, the whole file; `test_plasticos_and_l9_ops_are_equal...` |
| AC-8 | U `test_nothing_in_the_pack_learns` |
| AC-9 | U `test_the_pack_is_admitted_and_only_proposed`, `test_nothing_outside_tests_and_records_names_the_pack` |
| AC-10 | the next section |

## Entry conditions for a later trial

This lane authorizes no trial. One that uses this pack needs all of these first:

1. Its own authorization by the operator, naming this pack and its version.
2. A new question set with a key, written and frozen before any run, by someone who does not change the pack afterwards. The questions of the earlier trial are not used again.
3. A stated claim rule, with a comparison against work without the graph, that can come out as "no advantage".
4. A producer for each fact class that states time and evidence. None exists today: the pack has only been loaded with synthetic statements.
5. The settings of the section before, on for the trial's tenant only.
6. Weights fixed before the first run. They are proposals and nothing supports them.
7. A tenant of its own, apart from `l9-ops` and every product.

## Known limits and notes

- An answer carries no `fact_status`, so by the fact status contract v1 whether a fact is current is not known. An answer shows what was last stated.
- An edge between capabilities, or from a finding to what it blocks, ends only when it is withdrawn, and the engine's two withdrawal settings are off by default.
- A proposal that its owner drops stays until a later statement replaces it or its link to the intervention is withdrawn.
- A cited reference can be an older statement, or one that says a finding is closed: the calculation read it too.
- The graph tests need Neo4j. The pull request's required checks run on plain runners, so they are run by hand and by the repository's deep test plan.
- Three existing tests list the packs and gained one entry each: `test_evidence_gap_field_mapping.py`, `test_legacy_pack_serving_boundary.py`, `test_outcome_vocabulary_required.py`. Imported from `tools/lower_topology_packets.py`: `canonical`, `sha256`.
