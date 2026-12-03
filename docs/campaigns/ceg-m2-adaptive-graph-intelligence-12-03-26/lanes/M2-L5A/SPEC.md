<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, lane-spec, m2-l5a, knownness]
owner: engine-team
status: active
/L9_META -->

# M2-L5A — unknown, known-zero and null-pass evidence stay distinguishable (CEG-local) (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under operator decision D1. **Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched `origin/main` at lane start (contains M2-L6 `13eb75c6`).
**Inputs:** `CENSUS.md` row M2-P04 (gaps 1–4). This lane takes the CEG-only part of the census's proposed M2-L5. The conflict carrier (gap 2) crosses the sync contract and is **not** in this lane; it is characterized here and left for a later contract decision.

## Objective

On a real disposable Neo4j through `handle_match` (flags set explicitly per test, never a default change):

1. **Gap 1 (known zero vs unknown).** `test_p04_conflicting_and_known_zero_inputs_are_distinguishable_in_the_match_row`: one candidate with an observed 0, one with the field absent, one whose evidence is conflicting. With `match_consumer_knownness_missing_evidence_enabled` on, assert the first two have distinct consumer representations (known 0 contribution vs `missing_evidence`). For the third, pin today's behaviour (no conflict carrier in sync or match) as a characterization of census gap P04-(2), with the post-fix assertion in the docstring; no skip or xfail.
2. **Gap 3 (null-pass gate).** A candidate that passes a gate because the compared value is null carries a marker in the match row (e.g. the gate name in a `null_passed_gates` list) when a new flag `match_null_pass_gate_marker_enabled` (default **False**) is on; with the flag off the response is byte-identical to `main`. Implement in the existing gate null-semantics / consumer-lowering path; no change to which candidates pass, their scores or their order.
3. **Gap 4 (health known zero).** Characterize `engine/health/field_analyzer.py:49` (`is_populated = value is not None`) with a unit test that pins today's behaviour (known 0 counted as populated like any value). No change to health in this lane.
4. **Census status lines.** Update `CENSUS.md` status lines for P03 (M2-L4, #656), P04 (this lane) and P05 (M2-L6, #657) to point at merged evidence. Status lines only.

## Write paths

- `engine/gates/null_semantics.py`, `engine/gates/compiler.py`, `engine/handlers.py` (match-row lowering only, signatures unchanged), `engine/config/settings.py` (one flag), `docs/FEATURE_GATES.md` (one section)
- `tests/integration/m2_knownness/**`, `tests/unit/test_m2_p04_*.py` (new)
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L5A/**` (`SPEC.md` byte-for-byte, `EVIDENCE.md`)
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md` (status lines for P03, P04, P05 only)

Read-only: `engine/config/schema.py` (no DomainSpec schema change), `engine/health/**`, `chassis/**`, `engine/boot.py`, packs, EIE, Gate. If the marker cannot be added without a schema or response-model change outside these paths, stop with a `CTO-QUESTION` and its failing test.

## Acceptance

- L5A-1: the named test exists, distinguishes known 0 from absent under the knownness flag, and pins the conflicting case as a labelled characterization of P04-(2).
- L5A-2: with `match_null_pass_gate_marker_enabled` on, a null-passed candidate carries the marker naming the gate; candidates, scores and order are identical with the flag on and off; with it off the response is byte-identical to `main` (test).
- L5A-3: health known-zero behaviour is pinned by a unit test; no health change.
- L5A-4: flag documented in `docs/FEATURE_GATES.md`; no default changed; nothing skipped, xfailed or weakened; existing gate and consumer-contract tests pass, named by id.
- L5A-5: `EVIDENCE.md` maps gaps 1–4 to test ids and states the conflict carrier as an open cross-owner contract (owner, what EIE would need to send).
- L5A-6: `make validate` and `make check` pass at the lane head.
