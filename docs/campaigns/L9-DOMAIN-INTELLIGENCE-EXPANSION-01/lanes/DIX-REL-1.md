<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, deployment-receipt]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-REL-1: what runs in which environment

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01, first part of lane DIX-REL. DIX-REL-2 adds the producer's outcome observations, the command, releases and declared profiles.

Brief-SHA256: 0c3bbf89e1bb576635828623ce537010cf35dc53a505dc9ad532dc0aaf3a3cca

`tools/lower_deployment_receipts.py` turns deployment receipts into graph facts, offline. Its module text holds the rules. No engine code or flag changes.

## Criteria of this part

`G` is `tests/integration/test_l9_facts_releases.py`, on Neo4j through the engine's own `sync`. `U` is `tests/unit/test_lower_deployment_receipts.py`. The auditor's tests are in the two files named `test_audit_deployment_receipts.py`.

| # | Criterion | Where it is shown |
|---|---|---|
| 2 | A receipt that did not pass deploys nothing; what ran before stays, unconfirmed. | `G::test_a_receipt_that_did_not_pass...` |
| 3 | A passing rollback moves its own environment only. | `G::test_a_rollback_moves...`, `G::test_a_recovered_first_deployment...` |
| 4 | Order, repetition and late loads change nothing. | `U::test_any_order...`, `G::test_order_repetition...`, the auditor's tests |
| 5 | A missing or expired receipt ends nothing. No receipt is never "not deployed". | `G::test_missing_and_expired...`, `G::test_a_passing_deployment...` |
| 7 | Each fact names its receipt digest; a receipt that does not verify is refused by name. | `U::test_the_pack_admits...`, `U::test_a_receipt_whose_digest...` |
| 8 | Loaded through `sync` with a pack of its own; PlasticOS answers are equal before and after. | `G::test_plasticos...` |
| 9 | What the real receipts contain, in words (amended by DIX-R1-REL). | next section |

DIX-REL-2 covers 1 and 6, the closed outcomes of 2, and the parts of 4, 5, 7 and 8 that concern observations, releases and profiles.

## What the real receipts contain

- A receipt names its product, environment, status, commit, image by digest and times. Deployments and rollbacks are lowered; an operation receipt changes no release and is only counted.
- Passing and failing deployments, and passing rollbacks, were seen. The statuses BLOCKED, UNKNOWN and PASS_WITH_FINDINGS and the recovery of a first deployment were not; synthetic receipts cover those.
- No failing receipt was seen with the producer's observation, so each of them leaves its outcome open.
- A receipt cannot tell a version. The link to a release goes through the commit.
- The evidence expires with the artifact that holds it, sooner than its workflow asks for. A gap is not an ending.

**Limit:** `DEPLOYED` is Cypher that a pack or an engine action must carry before a caller can ask it.
