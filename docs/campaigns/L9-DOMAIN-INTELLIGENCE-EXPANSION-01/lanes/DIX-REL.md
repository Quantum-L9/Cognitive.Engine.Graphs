<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, releases, deployment-receipt]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-REL: releases and deployments

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01

Brief-SHA256: 0c3bbf89e1bb576635828623ce537010cf35dc53a505dc9ad532dc0aaf3a3cca

## Objective

An offline reader that turns deployment receipts, GitHub releases and declared deployment profiles into graph facts, so
that the graph can answer what is released, what runs in which environment, and where declared, released and deployed
differ.

| Part | Where |
|---|---|
| The reader and the three questions | `tools/lower_deployment_receipts.py` |
| Fact definitions, a test pack of its own | `tests/fixtures/l9_facts/releases/pack/l9-facts-releases/spec.yaml` |
| Synthetic inputs | `tests/fixtures/l9_facts/releases/synthetic.py` |

It sends nothing. The pack is served nowhere, and no engine code or flag changes.

## Acceptance criteria

`G` is `tests/integration/test_l9_facts_releases.py`, on a real Neo4j through the engine's own `sync` action. `U` is
`tests/unit/test_lower_deployment_receipts.py`.

| # | Criterion | Where it is shown |
|---|---|---|
| 1 | Declared yes, released 1.1.0 and deployed 1.0.0 are three separate facts. | `G::test_declared_released_and_deployed_are_three_facts` |
| 2 | A FAIL, BLOCKED or UNKNOWN receipt never makes its release the deployed one. What ran before stays, unconfirmed where the outcome is open. | `G::test_a_receipt_that_did_not_pass_leaves_what_ran_before`, `G::test_a_stated_outcome_keeps_the_release_confirmed`, `G::test_a_no_effect_receipt_does_not_close_an_earlier_open_one` |
| 3 | A passing rollback makes its own image the deployed one in that environment only. | `G::test_a_rollback_moves_its_own_environment_only`, `G::test_a_recovered_first_deployment_makes_nothing_current` |
| 4 | Any order and any repetition give identical facts, and an older receipt never replaces a newer one. | `U::test_any_order_and_any_repetition_give_identical_facts`, `G::test_order_repetition_and_late_loads_change_nothing` |
| 5 | A missing or expired receipt retires nothing, and no receipt answers not observed. | `G::test_missing_and_expired_receipts_end_nothing`, `G::test_no_receipt_is_not_observed` |
| 6 | A draft is never a release, and a deployed commit that matches no release is reported. | `U::test_a_draft_and_an_unresolved_tag_are_counted`, `G::test_a_deployed_commit_without_a_release_is_reported` |
| 7 | Every fact names its receipt digest or release coordinate, and a receipt that does not verify is refused by name. | `U::test_the_pack_admits_every_row_and_every_row_names_its_evidence`, `U::test_a_receipt_whose_digest_does_not_verify_is_refused_by_name` |
| 8 | The facts load through CEG's own `sync` with a pack separate from `l9-ops`, and PlasticOS answers are equal before and after. | `G::test_plasticos_answers_the_same_before_and_after` |
| 9 | This document states what the real receipts contain. | [What the real receipts contain](#what-the-real-receipts-contain) |

## What the real receipts contain

Read on 2026-12-31 inside the lane's container, from every page of the artifact list. Nothing of it is committed.

89 different receipts, and the digest of every one verifies:

| Receipt | Environment | PASS | FAIL |
|---|---|---|---|
| Deployment | production | 54 | 7 |
| Deployment | staging | 8 | 6 |
| Rollback | staging | 4 | 0 |
| Operation | production | 10 | 0 |

- They cover 10 products in 12 product and environment pairs, from 2026-11-16 to 2026-12-31. The brief counted 60: a
  list read to its first pages only gives fewer.
- None is BLOCKED, UNKNOWN or PASS_WITH_FINDINGS. Those cases rest on synthetic receipts alone.
- Each of the 13 FAIL receipts states one unknown, names no previous release and has no producer observation. All 13
  therefore leave their outcome open.
- 20 receipts have the producer's own observation beside them. All 20 verify, name their receipt and say
  `state_changed`. That a failed deployment had no effect or was rolled back has not been observed on a real receipt.
- No first-deploy recovery has been recorded.
- Every artifact expires 90 days after it was made, although the workflows ask for 365. The first one expires on
  2027-02-14. What is not recorded before then is lost.

The reader took all 89: 66 made a release current, 13 are attempts, and the 10 operations are counted and not lowered.
In a scratch graph all 12 pairs answer confirmed. For this repository, whose releases and profile are public, the
answer was: declared in production and staging, released 2.8.0, deployed 2.8.0 in both.

## The facts

| Label | Key | What it is |
|---|---|---|
| `DeploymentReceipt` | `receipt:<digest>` | an observation of one target |
| `DeploymentProfile` | `profile:<owner>/<name>@<revision>` | an observation of what is declared |
| `ReleaseListing` | `listing:<owner>/<name>#<content>` | an observation of what is published |
| `ProductRelease` | `release:<owner>/<name>@<tag>#<content>` | one published release |
| `DeploymentTarget` | `target:<project_id>/<environment>` | identity only |
| `SourceCommit` | `commit:<sha>` | identity only |
| `Repository` | `repo:<owner>/<name>` | identity only, the key `l9-ops` uses |

| Edge | From, to |
|---|---|
| `RECORDED_FOR` | receipt, target |
| `MADE_CURRENT` or `ATTEMPTED` | receipt, commit |
| `ROLLED_BACK_FROM` | rollback receipt, the commit it ended |
| `PROFILE_IN`, `DECLARES` | profile, repository or target |
| `LISTING_OF`, `LISTS` | listing, repository or release |
| `TAGS_COMMIT` | release, commit |

These names are proposals to the owner of the `l9-ops` pack.

## Decisions

- **Nothing stored is called current.** Every node is immutable under its key, and the newest observation is found when
  the question is asked. A late load of an old run therefore changes nothing, and no engine flag is needed.
- **`previous_release` of a deployment is not evidence of what ran.** It is the release to return to. After the same
  version is deployed again it names an older one.
- **A rollback receipt without `previous_release` is not a rollback.** The deployment tool writes one when it recovers a
  failed first deployment, with PASS and the failed release's own image. It makes nothing current.
- **The producer decides an outcome, not this reader.** Only its own verified observation closes the outcome of a
  receipt that did not pass. `rolled_back` confirms the earlier release only if the receipt names the same image.
- **`no_effect` says nothing about what runs,** so it leaves the status as the receipts before it left it.
- **A profile is read whole, so a newer one ends a target it drops.** A listing does that only when it was read to its
  last page. Either way the answer names the observation that ended the fact.
- **`no_matching_release` needs a complete listing at least as new as the deployment.** Otherwise the match is
  `not_known`.
- **One receipt that does not verify refuses the whole run,** as `tools/lower_topology_packets.py` does. A part of the
  history that looks complete would be worse.
- **Not lowered:** hosts, addresses, keys and commands of a profile; steps and error texts of a receipt.

From `tools/lower_topology_packets.py` this imports `MAX_BATCH`, `canonical` and `sha256`.

## Known limits

- The three questions are Cypher that a pack or an engine action has to carry before a caller can ask them. `match`
  alone cannot give these statuses.
- What a product released is found through its profile, which names its repository. Without a profile the released
  answer is empty, and a deployed commit still finds its release.
- A profile at one commit and a listing are recorded by whoever builds the index. This reader fetches nothing.
- `retired` here means that a complete newer observation, named in `ended_by`, no longer states the fact. No edge carries
  the engine's withdrawal mark, which needs a flag that is off by default.
- Two profiles of one repository with the same commit time are both read as the newest.
