<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2b-evidence-integrity, lane-spec, m2-l5b, conflict-carrier]
owner: engine-team
status: active
/L9_META -->

# M2-L5B — conflict carrier v1, CEG side (CEG-M2B-EVIDENCE-INTEGRITY)

**Status: ACTIVE — the CEG side of contract v1 is accepted by the CEG CTO; joint CEG/EIE contract admission is pending authoritative confirmation (operator D10 = B, 2026-12-04: EIE D16 was never ruled, so the earlier "EIE D16 ruled A" claim is withdrawn); scheduled in campaign CEG-M2B-EVIDENCE-INTEGRITY (operator 2026-12-04).** See [DECISION-RECONCILIATION-D15-D19.md](../../DECISION-RECONCILIATION-D15-D19.md). Issued by CTO
session `session_01FYrDGZ1WdUuF6P9Arng2BZ` under operator decisions D1 (GO) and **D5 =
JOINT**. **Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched
`origin/main` at lane start (contains M2-CLOSE `90a4ba5c`).
**Inputs:** `CENSUS.md` M2-P04 gap 2; `lanes/M2-L5A/EVIDENCE.md` "Conflict carrier";
M2-L5A characterization of the conflicting case (P04-(2)).

## Contract v1 (CEG v0 + EIE's three amendments; CEG side accepted by the CEG CTO; joint admission pending authoritative confirmation, operator D10 = B)

EIE → CEG, node sync row from the enriched writer, two-writer target, for a
provenance-governed field `F`:
- `F_state`: `"known"` | `"conflicting"` | `"unknown"`. If absent, it means `known`.
  `unknown` is EIE's deliberate "could not determine".
- `F_conflict`: `{"candidates": [{"value": <scalar ≤ 256 chars>, "source": "observation"|"claim"|"inference", "confidence": 0..1}, …] (2..8), "evidence_ref": <optional str>}`.
  Required with `conflicting`, forbidden otherwise. Never carried for a field the pack
  declares PII-class.
- Both ride under the row's `line_provenance: "enriched"` and its `sync_version`, with the
  same stale guard and strictly-greater rule as v1 retraction. A null `F` never clears.

## Objective (flags default **False**)

1. **Store** (`sync_conflict_marker_enabled`; requires `sync_provenance_precedence_enabled`
   and the writer-scoped line contract; refuse start-up otherwise):
   - store `F_state` / `F_conflict` beside `F`;
   - never overwrite or relabel an observed `F`. On an observed `F` the marker is an
     annotation ("observed, contested by enriched evidence");
   - a later enriched row (strictly greater version) without `F_state` resets the
     marker to `known`;
   - an observed write never clears an enriched-sourced marker;
   - `unknown` is stored as an annotation and never clears an observed `F`.
2. **Admit/refuse:**
   - `conflict_marker_field_not_governed`: the field is not provenance-governed;
   - `conflict_marker_invalid`: bad state, candidate count, value length, source or
     confidence, or `F_conflict` without `conflicting`;
   - `conflict_marker_pii_field`: the field is declared PII.
3. **Project** (`match_consumer_conflicting_evidence_enabled`):
   - a match row lists each contested field in `conflicting_evidence` (field, state,
     candidates, evidence_ref) and each `unknown` field in `missing_evidence` with reason
     `unknown_by_source`;
   - its contribution is reported with `contested: true`;
   - candidates, scores and order are identical with the flag on or off (no scoring
     change in M2).
4. **Flip** the M2-L5A P04-(2) characterization under the flags. The flag-off
   characterization stays and passes unchanged.

## Write paths

- `engine/sync/row_contract.py`, `engine/sync/generator.py`, `engine/handlers.py`
  (sync apply/ack and match-row lowering only), `engine/config/settings.py`,
  `docs/FEATURE_GATES.md`
- `tests/unit/test_m2_p04_conflict_*.py`, `tests/integration/m2_conflict/**` (new);
  `tests/integration/m2_knownness/**` may gain flag-on siblings only
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L5B/**`

Read-only: `engine/config/schema.py` (no DomainSpec schema change), scoring, gates,
`chassis/**`, packs, EIE, Gate.

## Acceptance

- L5B-1: real Neo4j: a conflicting marker on an enriched `F` is stored, projected in
  `conflicting_evidence`, and contributes `contested: true`; ranking is unchanged.
- L5B-2: a conflicting marker on an observed `F` never changes `F` or its provenance.
- L5B-3: reset to `known` happens only by a strictly-greater enriched row; equal is a
  no-op, lower is refused `stale_sync_version`.
- L5B-4: `unknown` appears as `missing_evidence` with reason `unknown_by_source`. It is
  never cleared by observed data and never clears it.
- L5B-5: every refusal code is tested.
- L5B-6: flags off ⇒ byte-identical Cypher, responses and acks. M2-L5A and the
  existing sync/provenance suites pass unchanged, named by id.
- L5B-7: EVIDENCE.md cites contract v1 and both rulings, lists what is not claimed
  (EIE emission, rail), and gives the rail hand-off.
- L5B-8: `make validate` and `make check` pass.
