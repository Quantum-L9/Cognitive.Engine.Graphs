<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-action-graph-realization, lane-spec, ag-slice-1]
owner: engine-team
status: active
/L9_META -->

# AG-SLICE-1 — lane spec (CEG-ACTION-GRAPH-REALIZATION)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03.
**Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** `origin/main` @ `1e2df8830a0d557f3dcf914e1103acbfefdf1a52`.
**Campaign spec (input, not edited here):** the sealed pack on PR #647, branch
`docs/ceg-action-graph-realization-cto-pack` @ `c9df2556`,
`docs/campaigns/ceg-action-graph-realization-12-02-26/pack/ceg-revops-cto-pack-v2.zip`
(SHA-256 `abd5303e33915ad6e7bd8f97f1efae584898788d8c8f919d1cf57abb1fcfc50b`). Its
`CTO-PACK.md` §§5–9 are the binding semantics; this file narrows them to one lane.

## Objective

The pack's first proof slice through AG-01–AG-03: **native admission → supported
node AND relationship sync → real-Neo4j contextual action evaluation**, using
existing CEG mechanisms. Engine changes are selected only from failures this
slice demonstrates, and are not made in this lane (see Scope stops).

## Write paths

- `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-SLICE-1/**` (this spec, `EVIDENCE.md`, `GAPS.md`)
- `tests/fixtures/action_graph/**` (neutral synthetic pack/fixture; headered per C-18)
- `tests/integration/action_graph/**` (real-Neo4j witnesses, testcontainers, disposable DB)
- `tests/unit/action_graph/**` (loader/compile-level witnesses)

Files whose name starts with `test_audit_` under those test paths belong to the
auditor; the builder never edits or deletes them.

## Non-goals and read-only

- No edit to `engine/**`, `chassis/**`, `domains/**`, `docs/contracts/**`,
  workflows, Makefile/Repo.mk, `pyproject.toml`/`uv.lock`, settings or flags.
- No production RevOps pack in the served pack root; no deployment; no flag activation.
- AG-04 (consumer map, A17–A22) is a later lane. Record observations that bear on it
  in `EVIDENCE.md` under "AG-04 observations"; do not claim those rows.
- Do not extract or commit the pack; do not edit PR #647.

## Required realization

1. Start from the pack's `ceg-action-proof-spec.yaml` (SHA-256 `2d28b032…b3ec`).
   Revise it into `tests/fixtures/action_graph/` as needed, record the diff against the
   original and the new digest in `EVIDENCE.md`. Do not relabel it reviewed/production.
2. Close the fixture limits named in CTO-PACK §8: a declared, supported producer for the
   action→context relationship (`FOR_CONTEXT` or successor); an explicit action→target-entity
   binding; an action-instance identity that includes target, context and material
   parameters, declared through the sync owner's single unambiguous `idproperty`.
3. Materialize nodes and edges through the supported sync path (handler/sync entry
   point, not raw Cypher seeding) for the end-to-end witness. Direct seeding is allowed
   only in focused evaluation tests and must be labeled as such.
4. Evaluate through the existing match entry path against a real disposable Neo4j
   (pattern: `tests/integration/test_dimension_knownness_real_graph.py`). Never point a
   test at a non-disposable database.
5. For every discriminating witness record the compiled Cypher and bound parameters.

## Acceptance

Each row below gets a disposition in `EVIDENCE.md`: demonstrated (test id + observed
vs independently expected result), already satisfied (exact evidence), inapplicable
(scope argument), or blocked (exact counterexample + owner). Row text is CTO-PACK §7.

- A01: the exact fixture bytes pass the complete native domain loader with safety guards on; YAML parsing alone does not count.
- A02: two actions on one entity and one action type on two entities are separately identifiable and ranked.
- A03: each candidate binds to its intended target and context; a materially different parameter set cannot overwrite another instance.
- A04: supported sync creates the required nodes and edges; a replay duplicates nothing; missing endpoints and stale/update cases follow the declared native contract.
- A05: pack identity, request tenant and graph database agree; another tenant's context or evidence cannot satisfy the request.
- A06: required-but-unconfirmed or missing terms exclude the dependent offer; a no-terms action stays eligible.
- A07: an unavailable, suppressed or hard-failing candidate cannot regain rank through score or top-N.
- A08: a high-value unrelated context cannot raise a requested-context candidate even when another relation makes an EXISTS gate true.
- A09: a missing required relationship fails; an optional relationship preserves unknowns and cannot bypass a material gate.
- A10: duplicate paths produce no duplicate output and borrow no inapplicable context; best-path selection is documented.
- A11: changing one related fact or relationship reverses ranking among eligible candidates in the independently expected direction while their own scalar inputs stay fixed.
- A12: an observed zero stays known; a missing material utility operand is unknown and fails a hard knownness constraint.
- A13: null, non-finite or out-of-domain inputs do not acquire a valid score by fallback or clamp.
- A14: with only negative-utility actions, explicit abstention ranks first; the zero-utility tie rule is recorded as observed deterministic behavior, not positive benefit.
- A15: within [-1000, 1000] native score order equals utility order via (1000+U)/2000.
- A16: identical frozen inputs give identical distinct action IDs and order regardless of insertion/path order; eligibility and hard arbitration precede the top-N cut.
- Every needed engine change is recorded in `GAPS.md` as: required behavior → current source behavior (file:line) → smallest failing counterexample (test id) → owner → smallest justified change → acceptance row.

## Scope stops

A demonstrated generic engine gap is a `CTO-QUESTION` carrying its `GAPS.md` entry and
the failing test, never an edit. Rows unaffected by the gap continue. The CTO decides
whether the repair joins this lane or a stacked lane; until then the gap's witness stays
on the branch only in the form the CTO answer names. Never skip, xfail or weaken a test
to get green (rule 95).
