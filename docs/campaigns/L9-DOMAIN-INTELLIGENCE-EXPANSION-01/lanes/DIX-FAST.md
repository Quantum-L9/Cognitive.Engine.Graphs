<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign, ci]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, ci, pull-request-tests]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-FAST: fast safety checks on pull requests

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01. Basis: operator decision of 2026-12-31 (Eastern time).

## Objective

A pull request that breaks a test it owns, or one of three protected areas, goes red within 60 seconds of tests. The whole suite stays nightly.

**Not active yet.** Core runs no test on this repository's pull requests until its own entry for CEG says `mode: on`. This change prepares CEG for that day and switches nothing on. The check it will run in, `Analyze (central Core)`, is already required on `main`.

## Who does what

| Part | Owner | Where |
|---|---|---|
| Finding the tests a change can affect, the limits, the run | Core | [pr-test-scope.md](https://github.com/Quantum-L9/l9-ci-core/blob/main/docs/pr-test-scope.md) |
| Which tests run on every pull request | CEG | [`.l9/pr-always-run.json`](../../../../.l9/pr-always-run.json) |
| What runs when Core cannot tell what a change affects | CEG | `PR_FAST_TESTS` in [`Repo.mk`](../../../../Repo.mk) |

CEG has no selection of its own, no workflow job and no map.

## The always-run list

Ten files, the most Core allows. Core runs them first, also when only documentation or data changes, and on top of the limit of 20 files.

| Area | File | What it holds |
|---|---|---|
| PlasticOS | `test_viability_plasticos_pack.py` | every statement, parameter and order of a match, byte for byte, in both directions |
| PlasticOS | `test_scoring.py` | the declared dimensions and weights, and the one score that changed since pack 1.8.0 |
| Tenants | `test_admin_tenant_binding.py` | an admin action reaches the caller's own domain only |
| Tenants | `test_packet_store_actor_scope.py` | stored packets are read and updated under the right actor and organization |
| Pack contract | `test_domain_neutrality_acceptance.py` | which packs are served, and that each declares what it uses |
| Pack contract | `test_extension_capture.py` | the compiled sync statements of every design pack |
| Pack contract | `test_domain_spec_schema_version_ledger.py` | a changed pack schema needs a new version |
| Architecture | `test_core_vocabulary_guard.py` | no product word in the engine |
| Architecture | `test_withdrawn_reader_coverage.py` | every relationship reader leaves out withdrawn edges |
| Architecture | `test_intake_unreachable.py` | nothing outside `engine/intake` imports it |

**Why the architecture guards are in it.** They read whole folders and name no file, so a selection by file name cannot find them. In the breaks below Core's selection found none of them.

**What two other files would have added.** `test_scoring_assembler.py` checks that PlasticOS price scores divide as decimals and that a weight override changes the statement. `test_capability_tenant_binding.py` checks that one tenant can neither revoke nor list another tenant's capabilities. Both are in `PR_FAST_TESTS`, and Core selects them when a change reaches them directly.

**Limit of the PlasticOS proof.** Neo4j calculates the scores, so a fast test can only hold the statement that calculates them. The real score values and their order are compared by the tests that need Neo4j, outside the pull request.

### Changing the list

- **Removing a listed test takes two pull requests:** the first takes it off the list, the second deletes or moves the file. Core reads the list from the base commit, and a listed file that is missing fails the check.
- A change to the list counts only after it is merged.
- A broken list fails every pull request except the one that brings a valid list.
- A green run without a listed file fails too. Core asks for at least one test of each file, and for a result of every test it picked there. CEG runs with `-m unit`, so a listed file needs tests with that mark. All ten have them.
- The file can hold no other key, so it has no L9_META header. `tools/l9_meta_injector.py` says why.

## The short `test-fast`

`PR_FAST_TESTS` used to name the whole unit suite, which takes minutes. It now names `tests/architecture` and the three areas, and the files that `docs/contracts/auth/rbac-policy.yaml` cites as proof and that `tests/contracts/test_known_gaps.py` therefore requires. `make test-fast` uses four workers. `make test` is unchanged: the whole unit suite, every night.

## Deliberate breaks

| Change | Result | Red through the list | Red through Core's selection |
|---|---|---|---|
| a docstring reworded (harmless) | green | – | – |
| PlasticOS: one weight 0.25 to 0.2 | red | `test_scoring`, `test_viability_plasticos_pack` | – |
| PlasticOS: order `DESC` to `ASC` | red | `test_viability_plasticos_pack` | `test_a6_match_acceptance` |
| Tenants: the check of the caller's domain switched off | red | `test_admin_tenant_binding` | – |
| Pack contract: a schema field without a new version | red | `test_domain_spec_schema_version_ledger` | `test_domain_spec_schema_export` |
| Pack contract: a new pack folder | red | `test_domain_neutrality_acceptance`, `test_extension_capture` | – |
| Owning test: the label check accepts everything | red | `test_domain_neutrality_acceptance`, `test_extension_capture` | `test_sanitize`, `test_cypher_utils`, `test_injection`, `test_contracts` |
| Architecture: a product word in the engine | red | `test_core_vocabulary_guard` | – |
| Architecture: the chassis imports `engine.intake` | red | `test_intake_unreachable` | – |
| Architecture: a relationship reader that keeps withdrawn edges | red | `test_withdrawn_reader_coverage` | – |
| Architecture: a new engine module that nobody imports | red | – | – (`test_contracts`, in `PR_FAST_TESTS`) |

Made in a local scratch copy that was never pushed, with the selector of l9-ci-core pull request 866 at `f7246f5b` and this branch's `make test-fast`, on `main` at `bc904183`. The runs on GitHub follow when CEG is switched on.

## Times

| Change | Files picked beside the ten | Seconds, 4 workers |
|---|---|---|
| PlasticOS pack | 20 | 37 |
| `engine/handlers.py` | 20 | 28 |
| `engine/config/schema.py` | 20 | 24 |
| `engine/config/settings.py` | 20 | 26 |
| `engine/utils/security.py` | 8 | 27 |
| unclear change: the ten files, then `make test-fast` in a second call | – | 15 + 17 |

With Core's limit of 20 files for CEG. With a limit of 40 the PlasticOS pack took 75 seconds.

Measured in a container with 4 cores, **not on GitHub**. They are the seconds of the test step alone; choosing the tests takes 3 to 5 seconds more. The required check took 51 to 79 seconds without any test on six pull requests of 2026-12-31; the tests come on top.

**A limit of 40 files is too wide here.** The time limit for CEG is 60 seconds. Core's pull request 866 therefore carries a limit of 20 for CEG.

## What this does not cover

- **Tests that need Neo4j or PostgreSQL.** Core leaves out the folders `tests/integration` and `tests/performance`, which its list of exclusions names for CEG. They take no place under the limit.
- **Tests that read a folder and are not on the list.** A new pack folder also breaks `test_legacy_pack_serving_boundary.py` and `test_outcome_vocabulary_required.py`, and a new engine module that nobody imports breaks `test_contracts.py`. The first two are found at night; the third is in `PR_FAST_TESTS`. A change to the PlasticOS design pack that forgets its test-only copy breaks `test_pack_provenance.py` and `test_native_strict_compatibility.py`, which a limit of 20 files leaves to the night.
- **A wide change.** When more files are affected than the limit allows, Core runs the nearest and leaves the rest to the night. It names their number.
- **Selected tests that the time limit cuts off.** Core stops the run, says so and leaves them to the night; that alone does not fail the check. If an always-run test was cut off, the check is red and names it.

## Checks for this change

- Each listed file passes, `tools/l9_meta_injector.py check` passes, and so does `make test-fast`.
- On `main` at `5c07ed78`, 66 unit test files were run: what the merges since `465e1a72` reach, every test that reads the pack folder, every test that names `l9-ops`, and the list. All passed but one, which was red on `main` itself since #979. #981 repaired it: it passes on `main` at `bc904183`.
- The full unit suite was not run here. The nightly runs it.
