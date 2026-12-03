<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-action-graph-realization, lane-spec, ag-04]
owner: engine-team
status: active
/L9_META -->

# AG-04 — lane spec (CEG-ACTION-GRAPH-REALIZATION)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under
operator decision D6 ("go … keep the campaign moving until close-out").
**Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** `origin/main` @
`48ca09b7adddc8c406196b7fedbfba4f90c6f671` (contains AG-SLICE-1, #649, and
CI-NIGHTLY-CEG, #650).
**Campaign spec (input, not edited here):** the sealed pack on PR #647, branch
`docs/ceg-action-graph-realization-cto-pack` @ `c9df2556`,
`docs/campaigns/ceg-action-graph-realization-12-02-26/pack/ceg-revops-cto-pack-v2.zip`
(SHA-256 `abd5303e33915ad6e7bd8f97f1efae584898788d8c8f919d1cf57abb1fcfc50b`).
`CTO-PACK.md` §6 (AG-04), §7 rows A17–A22 and §10 bind this lane.

## Objective

A caller can use CEG's result for the AG-SLICE-1 action graph without a second
ranker, inferred provenance or ambiguous action identity, and the combined change
preserves existing matching behavior. Build on the merged AG-SLICE-1 fixture,
producer and harness (`tests/fixtures/action_graph/`, `tests/integration/action_graph/`);
its `EVIDENCE.md` "AG-04 observations" section is the starting evidence.

## Write paths

- `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/**` (this spec,
  `CONSUMER-MAP.md`, `EVIDENCE.md`, `GAPS.md`, `evidence/**`)
- `tests/fixtures/action_graph/**`
- `tests/integration/action_graph/**`
- `tests/unit/action_graph/**`

Files named `test_audit_*` under those test paths belong to the auditor.
AG-SLICE-1's merged lane docs (`lanes/AG-SLICE-1/**`) are not edited; supersede in
this lane's docs instead.

## Non-goals and read-only

- No edit to `engine/**`, `chassis/**`, `docs/contracts/**`, workflows,
  Makefile/Repo.mk, `pyproject.toml`/`uv.lock`, settings or flags in this lane. A
  required consumer item that the current engine cannot emit lawfully is a
  `GAPS.md` entry plus a `CTO-QUESTION` (exact counterexample, owner, smallest
  justified change, affected row). The CTO decides whether a repair lane follows.
- No alternative response schema, no widened locked contract, no Gate/SDK or
  other-repository change. No live EIE→Gate→CEG→RevOps deployment, no decision
  replay, no outbound effects (CTO-PACK §6 AG-04: separate downstream acceptance).

## Required realization

1. **CONSUMER-MAP.md**: for every row a RevOps caller needs — action identity,
   target identity, context identity, score and its scale/meaning, per-dimension
   value and knownness, missing evidence, evidence references, exclusion/rejection
   diagnostics, response correlation vs durable decision identity, evaluation
   coordinates — name the exact emitted field (file:line of the producer) or the
   existing owner-bound trace, or state "not emitted" with the counterexample.
2. Exercise a bounded caller through the existing CEG entry path(s) actually
   reachable in-repo: the handler path and the contract-admission/lowering path if
   one exists for `match`. Label handler-only proof as handler-only; no real-Gate
   claim from a mocked client.
3. Add the target-gate discrimination witness the AG-SLICE-1 auditor flagged:
   removing the target gates (`correct_target`, `target_property`) must make a
   committed integration test fail.
4. Record per material witness: source head, spec/input digests, Neo4j and driver
   versions, tenant/database identity, effective flags/weights, query, parameters,
   independent expected result and observed result.

## Acceptance

Each row gets a disposition in `EVIDENCE.md`: demonstrated, already satisfied
(exact evidence), inapplicable (scope argument), or blocked (exact counterexample +
owner). Row text is CTO-PACK §7.

- A17: a consumer resolves each returned row to the exact action, target and context from actual emitted data, tested on a real graph; namespaced references are tested where the contract requires them.
- A18: score, knownness and missing-evidence data reflect their actual source; evidence refs and rejection reasons are demonstrated from emitted data, otherwise the row is recorded blocked with its counterexample; empty lists are never asserted as proof.
- A19: a reproduction record (spec hash/version, frozen fixture identity, query, parameters, effective flags/weights, evaluation time, source references) reproduces the same distinct action ids and order without fresh inference, tested.
- A20: what survives admission, lowering and result emission is demonstrated on the reachable entry path(s), and response correlation is distinguished from durable decision identity; any Gate leg not exercised is stated as not exercised.
- A21: affected native schemas, sync paths, existing entity-match directions, tenant boundaries and safety contracts keep their behavior: the targeted existing suites that cover them pass at the lane head, named by test id.
- A22: the lane records the evidence the CTO needs for the combined-revision proof; final A22 disposition is the CTO's at campaign close.
- The target-gate witness in item 3 fails when both target gates are removed and passes with them.

## Scope stops

A gap is a `CTO-QUESTION` carrying its `GAPS.md` entry and failing test, never an
engine edit. Rows unaffected by a gap continue. Never skip, xfail or weaken a test
to get green.
