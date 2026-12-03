<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-action-graph-realization, lane-spec, ag-04r, repair]
owner: engine-team
status: active
/L9_META -->

# AG-04R — consumer-field repair lane (CEG-ACTION-GRAPH-REALIZATION)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under operator
decision D6 ("keep the campaign moving until close-out"). Scope of GAP-2 is held for
operator decision D9; GAP-4 is excluded (recommended disposition: consumer follow-up at
the response-contract owner).
**Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched `origin/main`
(at or after `84bd422d`, which contains AG-SLICE-1 #649, AG-04 #651 and SYNTH-LP #652).
**Inputs:** `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md`
(GAP-1, GAP-3, GAP-5), `.../AG-04/CONSUMER-MAP.md`, `.../AG-04/EVIDENCE.md`, and the
sealed pack `CTO-PACK.md` §§6–7 (A18).

## Objective

Make CEG's existing contracted consumer fields truthful for A18, behind feature flags that
default off, so existing matching output is byte-identical with the flags off:

- **GAP-1:** a dimension whose `dimension_known[name]` is `False` gets no
  `feature_contributions` entry and is listed in `missing_evidence`
  (`engine/handlers.py` `_attach_match_consumer_fields`, ~L853–921).
- **GAP-3:** an opt-in diagnostic that reports candidates excluded by gates with their
  failed gate ids as the already-contracted `FailedGate{gate_id, reason, evidence_refs}`
  (`engine/models/payloads.py`). Excluded candidates never enter ranking, `rank`,
  `top_n` or the ordered candidate list. Use only shapes the payload contract already
  defines; if the diagnostic cannot be returned without a new response key or model
  field, stop with a `CTO-QUESTION` naming the exact shape you need.
- **GAP-5:** with its flag on, `feature_contributions[].contribution` is the weighted
  contribution (the amount that enters `score`, so contributions of known dimensions
  sum to the score within float tolerance); the raw value stays in `dimension_scores`.
- **GAP-2 (pending D9):** not in scope until the CTO sends `CTO DIRECTIVE AG-04R GAP-2`.
  Design GAP-1/3/5 so GAP-2 can be added in the same lane without rework.

## Write paths

- `engine/handlers.py` — internal functions only; no handler signature, registration or
  public payload change.
- `engine/config/settings.py` — new flags only, each default `False`.
- `docs/contracts/FEATURE_FLAG_DISCIPLINE.md` / `docs/FEATURE_GATES.md` — flag entries
  only, if the repository's flag rules require registering a new flag there.
- `tests/unit/test_ag04r_*.py` (new) and `tests/integration/action_graph/**` — new and
  updated tests. Other existing unit tests are read-only: if one must change, that is a
  `CTO-QUESTION`.
- `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04R/**` — this spec,
  `EVIDENCE.md`.
- `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/{GAPS,CONSUMER-MAP,EVIDENCE}.md`
  — status lines only (gap → repaired behind flag `<name>`, with the test id).

Read-only: `engine/config/schema.py`, `engine/models/**`, `chassis/**`, every other
`engine/**` file, workflows, Makefile/Repo.mk, `pyproject.toml`/`uv.lock`. A required
change there is a `CTO-QUESTION`.

## Acceptance

- R1: with every new flag off, existing match output is unchanged: the targeted existing match/scoring/consumer-field suites named in AG-04 A21 pass unchanged, and an added test asserts byte-identical response rows for the AG-SLICE-1 fixture with flags off versus the base revision's recorded output.
- R2 (GAP-1): with its flag on, a known-unknown dimension yields no contribution entry and appears in `missing_evidence`; with it off, the existing GAP-1 characterization test still holds. Both are real-Neo4j tests.
- R3 (GAP-3): with its flag on, each gate-excluded candidate is reported with the failed gate ids and reasons in `FailedGate`, never appears in the ranked list, and does not change `rank`, `top_n` or scores of eligible rows; with it off, the existing GAP-3 characterization test still holds. Real-Neo4j tests, including a decoy where a high-scoring candidate fails a gate.
- R4 (GAP-5): with its flag on, contributions of known dimensions sum to `score` within tolerance at non-unit weights (the auditor's 0.5-weight case gives 0.2625), while `dimension_scores` keeps the raw value; with it off, the auditor's `test_audit_ag04_contribution.py` behaviour is unchanged.
- R5: every new flag is declared in `engine/config/settings.py` with default `False`, documented where the repository's flag discipline requires, and covered by a unit test asserting its default.
- R6: the AG-04 docs carry status lines mapping each repaired gap to its flag and test id; A18's disposition is restated in AG-04R `EVIDENCE.md` with flag-on evidence.
- R7: `make validate` and `make check` pass at the lane head; targeted tests named by id in the PR body; nothing skipped, xfailed or weakened.

## Scope stops

No change to handler signatures, `engine/config/schema.py`, the payload models or the
response shape; any need for one is a `CTO-QUESTION`. GAP-4 is out of scope.

## Addendum — GAP-2 (CTO, 2026-12-03, operator decision D9 = GAP2)

GAP-2 joins this lane. Write paths add `engine/config/schema.py` (one new optional field
on `FeatureCatalogEntry` only) and `tests/fixtures/action_graph/**` (fixture declares the
new field). Acceptance:

- R8 (GAP-2): `FeatureCatalogEntry` gains one optional field naming the candidate property
  that carries a feature's evidence reference (default `None`, so every existing pack
  admits unchanged). With a new default-off flag on and the field declared, emitted
  `feature_contributions[].evidence_refs` (and `FailedGate.evidence_refs` where GAP-3
  reports a gate on that feature) carry the candidate's reference, validated against
  `ENTITY_REF_PATTERN` (`engine/models/payloads.py`); an invalid or missing reference is
  never emitted as valid evidence (empty list plus the feature in `missing_evidence` when
  `evidence_required`). Flag off or field absent: output unchanged. Real-Neo4j tests for
  valid, invalid and missing references, plus a loader test that existing packs still
  admit unchanged.
- No other schema change; `engine/models/**` stays read-only.

## Addendum — GAP-3 response shape (CTO answer, 2026-12-03)

Option (a) of the builder's question. The payload contract already models it:
`MatchCandidate` has `eligible: bool`, `rank: int | None` and
`failed_gates: list[FailedGate]`, and `eligible_rank_rule` forbids a rank on an
ineligible candidate (`engine/models/payloads.py`). No new response key (option (b) was
refused). These constraints supersede the "never enter the ordered candidate list"
wording above:

1. With the GAP-3 flag on, gate-excluded candidates are appended to `candidates` after
   every eligible row, with `eligible=false`, `rank=null` and `failed_gates` populated
   (`gate_id`, `reason`; `evidence_refs` per GAP-2 when that flag is on). `score` is set
   only as the contract permits: null unless a score was genuinely computed, never
   fabricated.
2. Eligible rows are unchanged: same membership, order, rank, score and `top_n` cut.
   `top_n` applies to eligible rows only; excluded rows are not counted against it.
   `total_candidates` keeps its current meaning (if it must change, that is a
   `CTO-QUESTION`).
3. The diagnostic is bounded: the number of excluded rows is capped by a declared
   constant or flag-paired setting with a small default, and the cap is documented. It
   is never unbounded.
4. Flag off: the candidates list is byte-identical to today (R1).
5. A real-Neo4j test with a high-scoring gate-failing decoy proves 1–4, and a test
   asserts every emitted row validates as `MatchCandidate`, including
   `eligible_rank_rule`.

## Addendum — GAP-2 schema contract and fixture (CTO answer, 2026-12-03)

**Write paths, added:**
- `engine/config/domain_spec_schema_version.py`: `DOMAIN_SPEC_SCHEMA_VERSION` 1.4.0 → 1.5.0.
- `docs/contracts/data/models/domain-spec.schema.json`: pure `tools/export_domain_spec_schema.py` output, nothing hand-edited.

**Reason.** The new optional `FeatureCatalogEntry.evidence_ref_property` changes the
generated DomainSpec schema. The module's own bump rule makes a new optional field a
**minor** bump, since every spec that validated still validates. The artifact must be
regenerated in the same change for `tests/contracts/test_domain_spec_schema_export.py` to
pass. Consumers pinned to 1.4.0 by version and sha256 (e.g. the semantic compiler) re-pin
through a CTO hand-off at close-out. No other repository is edited.

**Fixture.** Option (b): the committed `tests/fixtures/action_graph/action-proof/spec.yaml`
stays byte-identical, since its digest is pinned by the merged A01 tests. R8 declares
`evidence_ref_property` on an in-memory variant served by the test.

