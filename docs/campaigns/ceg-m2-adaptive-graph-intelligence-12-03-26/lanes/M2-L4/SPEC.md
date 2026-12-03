<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, lane-spec, m2-l4, echo]
owner: engine-team
status: active
/L9_META -->

# M2-L4 — echo witness: duplicate and echoed evidence (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under operator decision D1. **Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched `origin/main` at lane start (contains M2-L0 `a56d5428`). Runs in parallel with M2-L1 (#655); write paths are disjoint.
**Inputs:** `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md` row M2-P03 (evidence, gaps 1–3, proposed lane M2-L4).

## Objective

Pin, on a real disposable Neo4j through `handle_sync` with the graph-read trigger on and a recording Gate double (flags set explicitly per test, never a default change), what CEG does today when evidence arrives twice or comes back as an echo of its own finding:

1. **Exact duplicate** — an identical row replayed (same `sync_version`) and an identical row from the other writer: one obligation, one emission, nothing rewritten. Reference existing witnesses by id where they already prove a step; do not duplicate them.
2. **Value echo** — EIE returns CEG's finding F unchanged at a higher `sync_version`: `already_in_graph` / `same_findings`, no second emission, obligation unchanged.
3. **Derived echo (the gap, characterization)** — `test_p03_eie_writeback_derived_from_a_ceg_finding_does_not_retrigger_as_new_support`: CEG emits F; an enriched row returns F plus a field derived from F at a higher `sync_version`. Assert exactly what happens today: whether `evidence_revision` changes, whether the rule re-fires, how many obligations and emissions result, and whether ranking moves if a score reads the derived field. The test name states the desired property; if today's behaviour violates it, the test pins today's behaviour and is labelled as a characterization of census gap P03-(2), with the assertion that would hold under the fix written in its docstring. It must not be skipped or xfailed.
4. **Unversioned replay** — a row without `sync_version` replayed after a versioned one: pin today's behaviour (census gap P03-(3)).

## Write paths

- `tests/integration/m2_echo/**` (new; reuse `tests/integration/action_graph/conftest.py` and the M2-L1 harness by import once #655 is merged; until then import only from `main`)
- `tests/unit/test_m2_p03_*.py` (new, if a unit-level witness is cheaper)
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L4/**` (this spec as `SPEC.md`, `EVIDENCE.md`)

Read-only: `engine/**`, `chassis/**`, every pack (use synthneutral as on `main`; no pack change in this lane), `CENSUS.md` (the CTO updates its status line after merge), EIE, Gate. **No engine change.** A fix needs a contract decision on a provenance origin label (cross-owner); record it in `EVIDENCE.md` as the proposed follow-up, do not implement it.

## Acceptance

- L4-1: steps 1–4 each have a named real-Neo4j test (or a cited existing test id for a step already witnessed), asserting obligation count, emission count on the recording double, obligation decision, and graph state.
- L4-2: the derived-echo test exists under the exact name above, pins today's behaviour precisely, and is labelled as a characterization of P03-(2) with the post-fix assertion in its docstring.
- L4-3: every flag set explicitly in the test; defaults unchanged; nothing skipped, xfailed or weakened; no engine, chassis or pack change.
- L4-4: `EVIDENCE.md` maps each step to test ids, states what is not claimed (Gate dedup, EIE's echo leak at `handlers.py:348-350` — EIE-owned), and names the proposed follow-up contract (origin label) with its owner.
- L4-5: `make validate` and `make check` pass at the lane head.
