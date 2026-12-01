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
Landed. #616 merged (merge commit 27869b20291fee755cddc6e12f658fd1d702aadc, head d3e3adad5840e63c6cbcce2a621e001800870dc5). #614 merged as squash f7855471ca57b0dd9f4ab383075b3571502925db, the union of #617/#618/#614; #617 and #618 closed unmerged as superseded (history in the #614 squash; audited heads 617 9ae032149054349fe470f028fb4d19c301db4aa3, 618 050b5d473d244390e4e8c6e13513ba4b032c1969, 614 4f68199859166523bfeb92e4b07f96a25f406608 pre-retarget). Auditor union PASS@e741dfc9de1afe8bb0a7f5a8fd15e517e08bfe30. Audit PR #619 closed; its finding was resolved on #616.

## Amendment (CONFIRMED, D23): graphonly declaration
The graph-only marker is a domain-spec declaration, not a wire member; A2 unchanged.

Proposed field: engine/config/schema.py PropertySpec (line ~254) gains `graphonly: bool = False` — Ask-First (schema.py affects all domain specs). Meaning: the declared field lives in the graph and has no CRM column; it is a normal declared field for gates/scores; consumers (Odoo, EIE graph-only toggle) read it to know not to expect a CRM mapping.

Captured `xenr_<name>` keys are graph-only by construction and never reach a gate/score until a reviewed spec declares them (contract test tests/contracts/test_extension_never_scored.py; not on main 296082d6, added by this lane).

Lane paths would widen by engine/config/schema.py (that field only) and a unit test that the field parses, defaults False and changes no compiled gate/scoring Cypher.

Status: CONFIRMED by master 2026-12-01 09:4xZ as D23 (operator approved capture with the explicit graph-only marker); proposal recorded in #615. Paths widened by engine/config/schema.py (PropertySpec.graphonly only), docs/contracts/PYDANTIC_YAML_MAPPING.md, tests/unit/test_graphonly_field.py; must prove a spec without the key compiles identically.
