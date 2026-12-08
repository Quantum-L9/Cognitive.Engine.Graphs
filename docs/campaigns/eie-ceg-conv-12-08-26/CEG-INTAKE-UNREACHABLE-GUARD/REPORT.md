<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaigns, intake, import-boundary, guard, evidence]
owner: engine-team
status: active
/L9_META -->

# CEG-INTAKE-UNREACHABLE-GUARD — Lane Report

Campaign: `eie-ceg-conv-12-08-26`
Lane: `CEG-INTAKE-UNREACHABLE-GUARD`
Repository: `Quantum-L9/Cognitive.Engine.Graphs`
Branch: `pec/w0/task-002`
Base SHA: `9fff37e04e183edb3dc1e8456bed021f27d71a18`

## Lane spec (verbatim)

The lane is `CEG-INTAKE-UNREACHABLE-GUARD`, the evidence guard that proves nothing
outside `engine/intake/` imports `engine.intake`. Its spec is quoted verbatim from
this campaign's task card (`TASK-001`, `CEG evidence guard: nothing imports
engine.intake`).

### Objective

> Add tests/architecture/test_intake_unreachable.py: an evidence-only static ast scan of engine/, chassis/, tools/ and tests/ (excluding itself) proving no module outside engine/intake/ imports engine.intake, recording any importer in an explicit allowlist, plus a planted self-check on a synthetic source string proving the scan detects import engine.intake and from engine.intake import x. engine/intake/ is neither modified nor deleted. The test passes on main (or records an importer), the self-check fires, the test is marked unit, and no production file changes. Standing constraints: preserve the architecture (one authoritative SemanticSpec compiled into a native CEG DomainSpec and a native EIE cartridge; each engine keeps its own contract, validation and responsibilities; no domain-specific logic hardcoded in either generic engine). Stay inside the declared paths. No skipped, xfail, deleted or weakened test; no scoring change; no edit to any path outside the declared paths, including build, environment, deploy/, infra/ and .github/workflows/ files.

### Write paths

```text
["tests/architecture/test_intake_unreachable.py"]
```

### Acceptance

Acceptance obligation `AC-TASK-001`:

> The test passes on main (or records an importer), the self-check fires, the test is marked unit, and no production file changes.

Validation commands (each expected `PASS`):

```text
python -m pytest -q -p no:cacheprovider tests/architecture/test_intake_unreachable.py
ruff check tests/architecture/test_intake_unreachable.py
```

## Change made

Added `tests/architecture/test_intake_unreachable.py` (140 lines, commit
`9fff37e0` — `pec: test_intake_unreachable output`). It is an evidence-only static
AST scan over `engine/`, `chassis/`, `tools/` and `tests/` (excluding itself) that:

- detects the absolute import spellings reaching `engine/intake/` —
  `import engine.intake`, `import engine.intake.<sub>`, `from engine.intake import x`,
  `from engine.intake.<sub> import x`, and `from engine import intake`;
- records any importer outside the package in an explicit allowlist
  (`_ALLOWED_IMPORTERS`, currently the three intake unit tests);
- asserts no unexpected importer exists and the allowlist has no stale entries;
- includes a planted self-check on a synthetic source string proving the scanner
  detects both canonical spellings rather than passing vacuously.

`engine/intake/` itself is neither modified nor deleted, and no production file
changes. The test is marked `@pytest.mark.unit`.

## Tests and their result

Before the change (base `d5493ec9`): `tests/architecture/test_intake_unreachable.py`
did not exist, so there was nothing to run and no result.

After the change (base `9fff37e0`, this worktree):

| Command | Result |
|---|---|
| `python -m pytest -q -p no:cacheprovider tests/architecture/test_intake_unreachable.py` | `... [100%]` — three tests collected and passed (`test_scan_sees_real_surfaces`, `test_no_module_outside_intake_imports_engine_intake`, `test_scan_detects_both_intake_import_spellings`); no failures, errors or skips; exit code 0 |
| `ruff check tests/architecture/test_intake_unreachable.py` | `All checks passed!`; exit code 0 |

## Hosted receipt

CI on the PR head is UNKNOWN until it runs. No PR has been opened and CI has not
executed against this lane's head; its hosted result will be known only once CI runs.
