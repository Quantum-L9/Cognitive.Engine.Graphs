<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, enrich]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-enrich-guard

## Objective
Close finding F-A: the dormant local enrich writer (`handle_enrich`, `engine/handlers.py:4756`, behind `enrich_local_writer_enabled=False`, `engine/config/settings.py:1216`) refuses system (`_`-prefixed) and sync-owned names in `_enrich_refuse_owned` (`engine/handlers.py:4743-4753`), but not two generated name classes: the `<X>_confidence` companion of a provenance-governed `X` (`engine/sync/row_contract.py` `confidence_companion`, `provenance_governed`), and any captured-extension `xenr_*` name (`EXTENSION_PREFIX`, `engine/sync/row_contract.py:1097`). Once the flag is on, enrich could write either and bypass the two-writer contract (A2, D18-D22).

## Decisions
Master approval 2026-12-01T19:44Z (CTO ASSIGN). Two-writer contract v1 + A2 (../contracts/).

## Scope & non-goals
Scope: refuse both name classes inside the existing refusal, with the same `ValidationError(msg, action="enrich", tenant=...)` shape as today's refusals, before any Cypher runs. Non-goals: no `handle_enrich` signature change, no flag-default change, no change to any currently allowed write other than the two newly refused name classes, and the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths
engine/handlers.py (the enrich refusal only: `_enrich_refuse_owned` and its call site in `handle_enrich`), tests/unit/test_enrich_guard_generated_names.py (new)

## Acceptance & required tests (tests first)
- With `enrich_local_writer_enabled=True`: an enrichment naming `<X>_confidence` for a governed `X`, or any `xenr_*` name, is refused with the existing error shape and no query is executed.
- Required test (master condition, 2026-12-01): a unit test runs with `enrich_local_writer_enabled=True` and proves the refusal holds for both name classes (a governed `<X>_confidence` and an `xenr_*` name), asserting the error and that no query ran. A test only with the flag off does not meet this.
- Apart from the two newly refused name classes, every existing refusal (system names, sync-owned names) and every currently allowed write is unchanged.
- Flag off behaves as today (`FeatureNotEnabled` before any spec load or graph access).
- Proof: `Analyze (central Core)` green on a head containing then-current main.

## Dependencies
None.

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
SPECIFIED; owner A2 (master-approved 2026-12-01T19:44Z). Spec published via #632 (folded from #633 at af16d100, its three review threads addressed there).
