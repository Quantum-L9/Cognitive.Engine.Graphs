<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, design-note, viability]
owner: engine-team
status: active
/L9_META -->

# Design note (2026-11-30/12-01, design only, HOLD): freight-versus-weight viability rule

Status: design accepted in shape by master; decisions V1–V12 with the operator. No lane until GO.

Request key (pack-owned schema): `query.viability = {"schema":"plasticos.viability/v2","tiers":[{"load_lbs":12000,"max_miles":200},{"load_lbs":20000,"max_miles":300},{"load_lbs":40000,"full_score_miles":300,"max_miles":500}]}`; `full_score_miles` optional (defaults to that tier's `max_miles`); the same list is the pack default; tiers keyed on weight only.

Between tiers: linear interpolation of max_miles and full_score_miles by load weight; below the lightest tier use the lightest; above the heaviest use the heaviest; exactly on a tier use that tier. Example: 16,000 lbs → 250/250; 30,000 lbs → 400 hard / 300 full.

Engine (generic, flag-gated, Ask-First schema.py/resolver.py): a pack-declared tier-table parameter group (typed, bounded members; min/max tiers) and a `tier_interpolate` derived-parameter kind producing hard_limit_mi and full_score_mi (safe_eval cannot index lists). A generic `georadius` gate excludes candidates beyond hard_limit_mi (nullbehavior pass when load weight absent → flagged `load_weight_absent`). geodecay gains optional plateau/cut-off parameters: score 1.0 to full_score_mi, linear to 0 at hard_limit_mi.

Validation order: schema id; tier count; types/required; per-value clamp to pack bounds (reported); then load_lbs strictly increasing, full_score_miles ≤ max_miles, max_miles non-decreasing. Any failure → key refused, pack defaults used, match proceeds.

Response: `parameter_groups.viability = {schema, outcome: applied|defaulted|clamped|refused, applied_tiers, evaluated:{load_lbs, max_miles, full_score_miles}, adjustments:[{tier, field, requested, applied, bound}], reason}`; reasons schema_mismatch | tier_count | member_missing | member_invalid_type | load_not_increasing | full_score_exceeds_max | max_miles_decreasing.

Step B (note only): net-back per lb = buyer price per lb − freight cost per lb(distance, weight); inputs as declared pack properties, observed (CRM) beats enriched (EIE estimate); new `netback` scoring type (Ask-First); optional net-back floor gate.

Who may tune: any match caller within pack bounds (System Admin restriction enforced in the CRM).

Open decisions V1–V12: see the CTO transcript summary; recorded by the master in MASTER_LEDGER.md.

## Decisions

- V1 [Ask-First] generic georadius gate (approve/reject; rec approve).
- V2 [Ask-First] plateau scoring: A geodecay plateau+cutoff / B new type / C pack customcypher (rec A).
- V3 missing load weight: A no cut-off + load_weight_absent / B refuse (rec A).
- V4 tier values settled by operator (closed).
- V5 net-back data owners: CRM observed, EIE enriched allowed, observed wins (rec).
- V6 per-value out of bounds: A clamp+report / B refuse key (rec A).
- V8 who may tune: A any match caller within bounds / B extra Gate capability (rec A; System Admin enforced in CRM).
- V9 [Ask-First] tier-table parameter group + tier_interpolate (rec approve).
- V10 refused key: A pack defaults + reason / B 422 (rec A).
- V11 max_miles non-decreasing (rec require).
- V12 bounds ≤8 tiers, 1,000–80,000 lbs, 0–1,500 mi (rec approve).
- V7 superseded by V9.
