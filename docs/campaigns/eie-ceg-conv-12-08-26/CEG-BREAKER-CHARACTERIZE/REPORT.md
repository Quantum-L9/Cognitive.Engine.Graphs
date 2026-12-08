<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaign, eie-ceg-conv-12-08-26, ceg-breaker-characterize, lane-report]
owner: engine-team
status: active
/L9_META -->

# CEG-BREAKER-CHARACTERIZE — lane report

**Campaign:** `eie-ceg-conv-12-08-26` — "CEG characterization: does a programming error trip the process-wide Neo4j breaker"
**Lane:** `CEG-BREAKER-CHARACTERIZE` (wave `W0`, workstream `WS-01`, lane name `lane`)
**Repository:** `Quantum-L9/Cognitive.Engine.Graphs`
**Base:** `d5493ec9` (lane start) → `c78d52bc` (`pec: test_breaker_failure_classification output`, TASK-001)

## Lane spec (verbatim from this campaign)

### Objective

> Add tests/unit/test_breaker_failure_classification.py, a test-only characterization recording current behaviour exactly: the classification of a Neo4j service or transient error, an OSError, a TypeError, a ValueError and a KeyError, and whether repeated TypeErrors open the breaker for a second tenant. The module docstring states the observed behaviour in one paragraph as evidence for the engine owner. No production change. Each case asserts the current classification; the tests are marked unit and pass; no production file changes. Standing constraints: preserve the architecture (one authoritative SemanticSpec compiled into a native CEG DomainSpec and a native EIE cartridge; each engine keeps its own contract, validation and responsibilities; no domain-specific logic hardcoded in either generic engine). Stay inside the declared paths. No skipped, xfail, deleted or weakened test; no scoring change; no edit to Dockerfile, compose, .env, deploy/, infra/ or .github/workflows/.

The lane's second task (`TASK-002`, "Lane report") has its own objective, verbatim: "Write docs/campaigns/eie-ceg-conv-12-08-26/CEG-BREAKER-CHARACTERIZE/REPORT.md: the lane spec (objective, write paths, acceptance) verbatim from this campaign, the change made, the tests and their result before and after the change, and a section titled \"Hosted receipt\" stating that CI on the PR head is UNKNOWN until it runs."

### Write paths

- `tests/unit/test_breaker_failure_classification.py` (`TASK-001` output `OUT-001`)
- `docs/campaigns/eie-ceg-conv-12-08-26/CEG-BREAKER-CHARACTERIZE/REPORT.md` (`TASK-002` output `OUT-002`)

### Acceptance

- **AC-TASK-001** — "Each case asserts the current classification; the tests are marked unit and pass; no production file changes."
- **AC-TASK-002** — "Report carries the spec and the Hosted receipt section."

## The change made

- Added `tests/unit/test_breaker_failure_classification.py` (94 insertions). No production change.
- The module docstring records the observed behaviour in one paragraph as evidence for the engine owner: under the shipped default `neo4j_circuit_ignore_client_errors=True`, every exception that is not a `neo4j.exceptions.ClientError` counts as a breaker failure — so `ServiceUnavailable`, `TransientError`, `OSError`, `TypeError`, `ValueError` and `KeyError` each count toward opening the breaker, while a plain `ClientError` is neutral (except `AuthError`/`TokenExpired`/`Forbidden`) — and because one `CircuitBreaker` named `neo4j` is shared by every tenant database, repeated `TypeError`s from one tenant open the breaker and the next query for a second tenant fails fast with `CircuitOpenError`.
- Two test classes:
  - `TestBreakerFailureClassification` — 6 parametrized cases asserting `_is_breaker_failure(exc) is True` for `ServiceUnavailable`, `TransientError`, `OSError`, `TypeError`, `ValueError`, `KeyError`.
  - `TestRepeatedTypeErrorsOpenBreakerForSecondTenant` — 1 async case driving repeated `TypeError`s on `tenant-a` up to the breaker threshold and asserting the shared breaker is `OPEN`, then that a query on `tenant-b` raises `CircuitOpenError`.
- `git diff --name-only d5493ec9 c78d52bc` lists only `tests/unit/test_breaker_failure_classification.py` — no production file changed.

## Tests and their result before and after the change

### Before

- `tests/unit/test_breaker_failure_classification.py` did not exist; the breaker failure classification had no test-only characterization.

### After (TASK-001 validation run, as recorded in its attempt receipt)

| Command | Result |
|---|---|
| `python -m pytest -q -p no:cacheprovider tests/unit/test_breaker_failure_classification.py` | 7 passed (6 classification cases + 1 second-tenant async case), exit code 0 |
| `python -m pytest -q -p no:cacheprovider tests/unit -m unit` | exit code 0; only pre-existing skips and one pre-existing xfail, no failures |
| `ruff check tests/unit/test_breaker_failure_classification.py` | All checks passed, exit code 0 |

## Hosted receipt

CI on the PR head is **UNKNOWN** until it runs. At the time this report was written no hosted CI run had executed on the PR head, so the hosted CI result is UNKNOWN.
