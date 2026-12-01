<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, viability]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-viability

## Status
HOLD (operator decisions V1–V3, V5, V6, V8–V12 open; see ../viability-rule-2026-11-30.md).

## Objective
CEG half of the freight-versus-weight viability rule over a request-scoped tier list.

## Decisions
M8, V1–V12.

## Scope & non-goals
Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths (when released)
engine/config/schema.py, engine/traversal/resolver.py, engine/gates/ (new georadius gate type), engine/scoring/assembler.py (geodecay plateau/cut-off), engine/handlers.py (match response parameter_groups assembly only), engine/config/settings.py, docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_viability_\*.py, tests/integration/test_viability.py

## Acceptance & required tests
Interpolation per the design note; validation order; outcomes below; flag off = today's match Cypher.

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
None; HOLD.

## FROZEN response vocabulary (2026-12-01) — match response, `parameter_groups.viability`

Present on every match response once the viability flag is on and the pack declares the `viability` group.

- schema: string — the pack's schema id (`plasticos.viability/v2`)
- outcome: one of exactly `applied` | `defaulted` | `clamped` | `refused`
  - applied: request key present, every value within pack bounds, all checks passed; request tiers used
  - defaulted: request key absent; pack default tiers used
  - clamped: request key present, one or more values clamped to pack bounds, all checks passed after clamping; clamped tiers used
  - refused: request key present but invalid; pack default tiers used; the match still runs
- applied_tiers: list of {load_lbs: number, max_miles: number, full_score_miles: number} — the tier table actually used (full_score_miles filled from max_miles where omitted)
- evaluated: {load_lbs: number | null, max_miles: number | null, full_score_miles: number | null} — limits applied to this request's load weight; all null when the weight is absent
- load_weight_absent: boolean — true when the match request carries no load weight; then no distance cut-off and no plateau are applied (V3 = A)
- adjustments: list of {tier: integer (0-based), field: "load_lbs" | "max_miles" | "full_score_miles", requested: number, applied: number, bound: "min" | "max"} — empty unless outcome is clamped
- reason: null unless outcome is refused; then exactly one of `schema_mismatch` | `tier_count` | `member_missing` | `member_invalid_type` | `load_not_increasing` | `full_score_exceeds_max` | `max_miles_decreasing`

Consumers must treat an unknown outcome or reason as `refused`.
