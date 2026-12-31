<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, releases, deployment-profile]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-REL-2: declared and released beside deployed

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01, second part of lane DIX-REL. It builds on [DIX-REL-1](DIX-REL-1.md).

Brief-SHA256: 0c3bbf89e1bb576635828623ce537010cf35dc53a505dc9ad532dc0aaf3a3cca

## Objective

`tools/lower_deployment_receipts.py` also reads recorded GitHub release listings and declared deployment profiles, so
that the graph answers what is declared, what is released, what is deployed, and where the three differ. It reads the
producer's own observation of an outcome, and it adds the command. It fetches and sends nothing. The pack is served nowhere, and no engine code or flag changes.

## Criteria of this part

`G` is `tests/integration/test_l9_facts_releases.py`, on a real Neo4j through the engine's own `sync` action. `U` is
`tests/unit/test_lower_deployment_receipts.py`. The auditor's tests are in `tests/integration/test_audit_release_facts.py`.

| # | Criterion | Where it is shown |
|---|---|---|
| 1 | Declared yes, released 1.1.0 and deployed 1.0.0 are three separate facts. | `G::test_declared_released_and_deployed_are_three_facts` |
| 2 | The producer's observation closes the outcome of a receipt that did not pass; observations that disagree leave it open. | `G::test_a_stated_outcome_keeps_the_release_confirmed`, `G::test_a_no_effect_receipt_does_not_close_an_earlier_open_one`, `G::test_observations_that_disagree_are_both_kept_and_confirm_nothing` |
| 4 | Order, repetition and late loads change no release and no target either. | `U::test_any_order_and_any_repetition_give_identical_facts`, `G::test_late_and_repeated_observations_change_no_release_and_no_target`, `G::test_a_load_that_stops_anywhere_ends_nothing`, the auditor's two tests on observations that differ |
| 5 | A declared target without a receipt answers not observed. | `G::test_no_receipt_is_not_observed` |
| 6 | A draft is never a release, and a deployed commit that matches no release is reported. | `U::test_a_draft_and_an_unresolved_tag_are_counted`, `G::test_a_deployed_commit_without_a_release_is_reported`, `G::test_a_deployed_commit_is_not_matched_to_a_release_that_ended`, the auditor's tests |
| 7 | Every new fact names its release coordinate or its profile's commit. | `U::test_the_pack_admits_every_row_and_every_row_names_its_evidence` |
| 8 | All facts load through `sync` with the lane's own pack, and PlasticOS answers are equal before and after. | `G::test_plasticos_answers_the_same_before_and_after` |

DIX-REL-1 covers 3 and 9, and the parts of 2, 4, 5, 7 and 8 that concern receipts alone.

## The added facts

| Label | Key | What it is |
|---|---|---|
| `DeploymentProfile` | `profile:<owner>/<name>@<revision>` | an observation of what is declared |
| `ReleaseListing` | `listing:<owner>/<name>#<content>` | an observation of what is published |
| `ProductRelease` | `release:<owner>/<name>@<tag>#<content>` | one published release |
| `OutcomeObservation` | `observation:<digest>` | the producer's own word on what a receipt left behind |
| `Repository` | `repo:<owner>/<name>` | identity only, the key `l9-ops` uses |

Edges: `PROFILE_IN` and `DECLARES` from a profile, `LISTING_OF` and `LISTS` from a listing, `TAGS_COMMIT` from a release to
its commit, `OBSERVES` from an outcome observation to its receipt. The names are proposals to the owner of the `l9-ops` pack.

## Evidence and completeness, per edge type

The status words follow the fact status contract v1, `docs/campaigns/l9-domain-operationalization-01-12-26-26/lanes/CEG-PACK-CURRENTNESS.md`
at `b86f8b6dacb71304a0d737bfec92ed1bfb7e8580`. A row without a status is not known.

| Edge types | Family of evidence | What a complete reading is |
|---|---|---|
| `RECORDED_FOR`, `MADE_CURRENT`, `ATTEMPTED`, `ROLLED_BACK_FROM` | one deployment or rollback receipt, named by its digest | None exists: receipts expire, so a set of them is never complete. Absence ends nothing; only a newer receipt of the same target does. |
| `OBSERVES` | one outcome observation, named by its digest | None exists. A missing observation leaves the outcome open. |
| `DECLARES`, `PROFILE_IN` | one deployment profile at one commit | The one file, read whole. Always complete for its repository. |
| `LISTS`, `LISTING_OF` | one listing of a repository's releases | Every page was read. The recording states it (`complete`); without that, absence ends nothing. |
| `TAGS_COMMIT` | one published release and the commit its tag names | As `LISTS`. A newer listing that shows the tag with other content ends the older record too. |

## Decisions

- **An outcome belongs to its observation, not to the receipt.** Two observations of one receipt that disagree are both
  kept, and the answer is unconfirmed whatever the load order.
- **What an observation holds is sent before the edge that makes it count.** A load that stops halfway therefore ends
  nothing.
- **`rolled_back` confirms the earlier release only for the same image,** and `no_effect` says nothing about what runs.
- **A profile is read whole, so a newer one ends a target it drops,** also when it names another product id. A listing ends
  a release when it was read to its last page, or when it shows the same tag with other content. The answer is then
  `retired`, and `ended_by` names that observation.
- **A deployed commit is matched to live releases only.** `ended_release_refs` names those that ended.
- **`no_matching_release` needs a complete listing at least as new as the deployment** and newer than every listing that
  showed a release of the commit. Otherwise the match is `not_known`.
- **A moved tag or an edited release is another record,** because the content is part of the key.
- **`differences` names what differs and never why.** What cannot be compared is named too (`release_match_not_known`,
  `declaration_not_known`), so an empty list means no difference.
- **Not lowered:** hosts, addresses, keys and commands of a profile.

## Known limits

- The questions are Cypher that a pack or an engine action has to carry before a caller can ask them.
- What a product released is found through its profile, which names its repository. Without one the released answer is
  empty, and a deployed commit still finds its release.
- `retired` rests on the newer observation. No edge carries the engine's withdrawal mark, which needs a flag that is off
  by default.
- Two profiles of one repository with the same commit time are both read as the newest.
