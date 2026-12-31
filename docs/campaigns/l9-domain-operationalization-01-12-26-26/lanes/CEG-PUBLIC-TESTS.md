<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-operationalization-01, lane, ci]
owner: engine-team
status: active
/L9_META -->

# CEG-PUBLIC-TESTS

Brief-SHA256: f55cd725019bdac630ff022efa8643cf7eabb2aed7a04b315bb82e5b3b28a9c9

## Objective

This repository is public. Its CI declared an external checkout of a repository that is not public,
so public runs fetched private source. l9-ci-core #858 withholds such a checkout from a public run
and reports that run as incomplete. CEG's required check, its leg of Core's nightly full suite and
its deep plan must need no private source, before and after #858 merges.

## Acceptance criteria

1. With no private checkout present, the tests that used it pass and none of them is newly skipped.
2. No file CEG's CI reads declares or fetches a private repository, and a test in CEG fails if such
   a declaration returns.
3. The deep plan runs its one pytest catalog without that checkout and still fails closed on its
   remaining required services.
4. `Analyze (central Core)` is green on the pull request head, and Core's code at #858's head does
   not report a run without the declaration as withheld.

## Decision

The declaration goes, with the parts of tests that could run only against the private source. A test
with an in-repository branch stays and keeps its assertions. No private code or fixture is copied
here. Whether a consumer maps CEG's response correctly is proved in the consumer's repository.

## What changed

| Piece | Change |
|---|---|
| `.l9/external-checkout.json` | removed |
| `.github/workflows/deep-plan.yml` | the external checkout step, its token and the check for its content are removed |
| `Repo.mk` `test-deep` | the same check is removed; the pytest command is unchanged |
| `tests/fixtures/match_response_contract.py` | the helpers that read the checkout are removed |
| Match response, score contract and partner identity tests | assert on CEG's own response: which refs name a partner, eligibility, rank, score and score scale |
| `tests/unit/test_outcomes_odoo_request.py` | its three tests skipped without the checkout; they now run on payloads valid under `docs/contracts/agents/tool-schemas/outcomes.schema.json` |
| `tests/unit/test_public_ci_sources.py` | new: the guard of criteria 2 and 3 |

## Evidence

- **Criterion 1.** With no checkout and no variable set: the changed unit tests and
  `test_plasticos_buyer_identity.py` pass with no skip. `test_match_odoo_response.py`,
  `test_score_contract.py` and `test_match_handler.py` in `tests/integration` pass on a real
  `neo4j:5.18-enterprise` with `CEG_REQUIRE_INTEGRATION=1` (30 passed).
- **Criterion 2.** Against the base tree `411616ea` the guard fails on the declaration and on
  `deep-plan.yml`, and passes here. It carries one recorded exception, below.
- **Criterion 3.** `CEG_REQUIRE_INTEGRATION=1` turns every skip under `tests/integration` into a
  failure (`tests/conftest.py`, `tests/unit/test_integration_requirement_guard.py`), so a missing
  Neo4j or PostgreSQL still fails the catalog. The guard pins the flag, both services and the single
  pytest command. The deep plan itself runs only on the default branch and was not run here.
- **Criterion 4.** Core at `b2a1976765d54463d902f128913ab1e96b208992` was run on both trees as a
  public run. On the base tree `checkout-external/checkout.py` sets `state=withheld` and
  `run.py` `report_external_checkout()` writes the withheld record. On this tree the step exits 0
  with no state, the function returns `False`, and no record is written.

## Dependabot

Dependabot pull request #903 failed the required check for the same reason (job 163658296352): a
Dependabot run has no value for the external read token, so the declared checkout was refused with
403 before any phase ran. This change removes that cause; #903 needs this commit in its base.

## Recorded exception

`.github/workflows/node-seam-acceptance.yml` checks out the private Constellation.Gate to run its
seam harness (owner decision 2026-12-22, recorded in that file). It is outside this lane. Core's
checkout step does not read it, so #858 does not affect it, and it is not a required check. The guard
names it as the only exception and fails when any other file uses it.
