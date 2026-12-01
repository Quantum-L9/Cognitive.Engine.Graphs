<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-l10-capture

## Objective
Implement D18–D22 and contract A2 (undeclared enriched keys captured as `xenr_<name>`, X_confidence companions, ack v1.1 additive, extensions_report, promotion).

## Decisions
D18–D22, A2 (../contracts/two-writer-contract-v1-A2.md, added by PR #609), frozen v1+A1+A1.1 (../contracts/two-writer-contract-v1.md).

## Scope & non-goals
Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths
engine/sync/row_contract.py, engine/sync/generator.py, engine/handlers.py (handle_sync result assembly + new admin extensions_report subaction — Ask-First: new admin subaction, approved by D20), engine/config/settings.py (sync_enriched_extension_capture_enabled, default False until proven), engine/config/loader.py (refuse `xenr_` declarations at admission), tools/propose_pack_extension.py, docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_extension_capture.py, tests/integration/test_extension_capture.py, tests/contracts/test_extension_never_scored.py

## Acceptance & required tests
Flag off = today's Cypher; enriched undeclared keys stored as `xenr_` within bounds, never on observed rows; out-of-bounds row refused extension_property_rejected; omitted extension key = no change; null never clears; observed declared value never overridden; X_confidence stored with its value and removed when observed overwrites; contract test that compiled gate/scoring/traversal Cypher never contains `xenr_`; promotion copies only into null declared properties; real-Neo4j witnesses incl. concurrent enriched+observed writes.

## Dependencies
After #604/#606/#607 merge.

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
Not yet dispatched (GO after #604).
