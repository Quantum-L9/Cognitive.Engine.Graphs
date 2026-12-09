<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, eie-ceg-conv, withdrawn-readers, lane-report]
owner: engine-team
status: active
/L9_META -->

# CEG-WITHDRAWN-READER-COVERAGE — lane report

Campaign `eie-ceg-conv-ceg-withdrawn-readers` (2026-12-08), wave `W0` (name `lane`), workstream `WS-01` (`ceg_withdrawn_reader_coverage`), target `TARGET-001` (Quantum-L9/Cognitive.Engine.Graphs). Two tasks: TASK-001 (the guard) and TASK-002 (this report). The lane's product change is committed at `09e68918a10841f3ab3515dfa7a8095c371d1fc1`, on top of base `d5493ec9ae6acf6c48d861595fc43a7add952a38`.

## Lane spec (verbatim from this campaign)

### Objective

> Add tests/architecture/test_withdrawn_reader_coverage.py: an ast guard that finds every relationship-reading Cypher site under engine/ and requires each to use engine/utils/withdrawn_edges.py or to appear in an explicit allowlist in the test with a one-line reason per entry; a planted self-check on a synthetic source string proving the guard fires; and an assertion with a docstring recording whether ExclusionGate in engine/gates/types/all_gates.py is reached by any runtime import path. No production file changes. The guard passes on main with a reasoned allowlist, the self-check fires, the ExclusionGate reachability is recorded as evidence, and the test is marked unit. Standing constraints: preserve the architecture (one authoritative SemanticSpec compiled into a native CEG DomainSpec and a native EIE cartridge; each engine keeps its own contract, validation and responsibilities; no domain-specific logic hardcoded in either generic engine). Stay inside the declared paths. No skipped, xfail, deleted or weakened test; no scoring change; no edit to Dockerfile, compose, .env, deploy/, infra/ or .github/workflows/.

TASK-002 (this report) objective, verbatim:

> Write docs/campaigns/eie-ceg-conv-12-08-26/CEG-WITHDRAWN-READER-COVERAGE/REPORT.md: the lane spec (objective, write paths, acceptance) verbatim from this campaign, the change made, the tests and their result before and after the change, and a section titled "Hosted receipt" stating that CI on the PR head is UNKNOWN until it runs.

### Write paths

- `tests/architecture/test_withdrawn_reader_coverage.py` (TASK-001)
- `docs/campaigns/eie-ceg-conv-12-08-26/CEG-WITHDRAWN-READER-COVERAGE/REPORT.md` (TASK-002)

### Acceptance

- AC-TASK-001: The guard passes on main with a reasoned allowlist, the self-check fires, the ExclusionGate reachability is recorded as evidence, and the test is marked unit.
- AC-TASK-002: Report carries the spec and the Hosted receipt section.

Validation (mechanical acceptance checks):

| Id | Command | Expected |
|---|---|---|
| VAL-TASK-001 | `python -m pytest -q -p no:cacheprovider tests/architecture/test_withdrawn_reader_coverage.py` | PASS |
| VAL-TASK-001B | `python -m pytest -q -p no:cacheprovider tests/unit -m unit` | PASS |
| VAL-TASK-001R0 | `ruff check tests/architecture/test_withdrawn_reader_coverage.py` | PASS |
| VAL-TASK-002 | `grep -q "Hosted receipt" docs/campaigns/eie-ceg-conv-12-08-26/CEG-WITHDRAWN-READER-COVERAGE/REPORT.md` | PASS |

## Change made

Added `tests/architecture/test_withdrawn_reader_coverage.py` (354 lines, commit `09e68918`) — the WITHDRAWN-READERS architecture guard (M2-L9 contract v1). No production file changed.

The guard treats `engine/utils/withdrawn_edges.py` as the single predicate every reader uses to skip a relationship-evidence edge whose source withdrew it (`_withdrawn`): `live_edge` for one relationship, `live_path` for a path. It scans every `*.py` file under `engine/` for relationship-reading Cypher sites and requires each site's file either to import `engine.utils.withdrawn_edges` or to be named in the test's `ALLOWLIST` with a one-line reason. A new relationship reader that neither applies the predicate nor is allowlisted fails the guard.

Coverage is explicit (partial coverage must not read as complete): scanned are all `*.py` under `engine/`, where a site is a code string literal matching a Cypher relationship pattern (`-[...]->`, `<-[...]-`, `-[...]-`, or the `relationships(...)` collection function); f-strings are read as the concatenation of their literal parts, and `+`-joined string constants in one statement are joined, so a pattern split across fragments is still found. A file is a withdrawn reader when it imports `engine.utils.withdrawn_edges`; every site in such a file is covered. Not scanned: anything outside `engine/` (the chassis owns no Cypher), comments, docstrings, and non-Python files. A file that cannot be read or parsed fails the guard rather than being skipped.

The guard also carries: a planted self-check on a synthetic source string proving the guard fires on an uncovered reader; self-checks that docstrings/comments/non-Cypher strings are not sites and that a withdrawn-aware or allowlisted file passes; and an assertion with a docstring recording that `ExclusionGate` (`engine/gates/types/all_gates.py`) is not reached by any runtime import path (the only importers are the dormant gate package, and no production `engine/`/`chassis/` module imports `engine.gates.registry` or `engine.gates.types`). The module is marked `unit`.

## Tests and their result before and after the change

### Before the change (base `d5493ec9`)

- `tests/architecture/test_withdrawn_reader_coverage.py` did not exist (`git cat-file -e d5493ec9:tests/architecture/test_withdrawn_reader_coverage.py` fails with "exists on disk, but not in 'd5493ec9'"). There was no withdrawn-reader coverage guard and no such test to run, so relationship-reading Cypher sites had no ratchet enforcing the withdrawn-edge predicate.
- The pre-existing unit suite (`tests/unit -m unit`) was green on the base; the change adds only a new architecture test file and touches no unit test or production code.

### After the change (head `09e68918`)

Recorded by the TASK-001 verification receipt `VERIFY-8ae3d4e577fd4449` (verified at `2026-12-08T23:03:45+00:00`, `verdict: PASSED_LOCAL`):

| Command | Result |
|---|---|
| `python -m pytest -q -p no:cacheprovider tests/architecture/test_withdrawn_reader_coverage.py` | PASS, exit 0 — `........` (8 passed) |
| `python -m pytest -q -p no:cacheprovider tests/unit -m unit` | PASS, exit 0 — full unit suite green; only pre-existing SKIPs (dormant domain packs, missing `rg`) and one documented XFAIL (`test_l9_org_pack_audit`) |
| `ruff check tests/architecture/test_withdrawn_reader_coverage.py` | PASS, exit 0 — `All checks passed!` |

The 8 guard tests are: the ratchet itself (every relationship-reading site covered), the non-vacuous scan (a non-empty reader population and `engine/handlers.py` present and withdrawn-aware), allowlist self-consistency, the planted synthetic self-check, docstring/comment exclusion, withdrawn-aware/allowlisted acceptance, and the ExclusionGate-reachability assertion.

## Hosted receipt

CI on the PR head is UNKNOWN until it runs. The campaign's authorization ceiling is `commit` / `inspect` / `local_write` with `remote_mutation: denied` and no `pull_request` grant, so no pull request has been opened from this lane's branch and no hosted CI run exists to cite. The hosted (CI) result for the PR head is therefore UNKNOWN until a PR is opened and CI runs on it; the local validation results above are the only results recorded so far.
