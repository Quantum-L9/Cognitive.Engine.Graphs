<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, design-note, interop]
owner: engine-team
status: active
/L9_META -->

# EIE↔CEG interoperability default-on (operator requirement M11) — design 2026-12-01

| Setting | Default on main 5e56820f | Target | Deployment config / prerequisite | Fail-closed behaviour |
|---|---|---|---|---|
| sync_declared_projection_enabled | True | True | none | — |
| childsync_foreach_projection | True | True | none | — |
| buyer_line_identity_enabled | True | True | pack childsync edgeidentity (line_id) | — |
| sync_row_type_validation_enabled | True | True | none | — |
| relationship_sync_enabled | True | True | Neo4j Enterprise 5.7+ | already fails closed (ExecutionError, nothing written) |
| sync_provenance_precedence_enabled | False | True once L5 merged + proven | pack declares X_provenance companions; requires declared projection | already refused if projection off (engine/sync/generator.py:190) |
| sync_writer_scoped_line_delete_enabled (L5, #604, not on main) | False | True once proven | SYNC_WRITER_NODE_PROVENANCE (PlasticOS: `{"odoo-plasticos-sync":"observed","enrichment-engine":"enriched"}`) | boot refuses `interop_prereq_missing: writer map empty` when any loaded pack declares a line_provenance row property and the map is empty; otherwise rows refused writer_node_unmapped |
| sync_enriched_extension_capture_enabled (L10) | not built | True once proven | requires writer-scoped flag | boot refuses if on without its prerequisites |
| trace_root_continuity_enabled | True | True | none | — |
| gate_signing_key_binding_enabled | True | True | L9_GATE_SIGNING_KEY_IDS | already refuses startup in staging/prod |
| init_schema_at_boot_enabled (L-SCHEMA, #603) | True (in PR) | True | none; Enterprise for existence constraints (Community: reported, not enforced) | boot failure policy per #603 |
| sync_undeclared_property_refusal_enabled | False | False (capture replaces it for enriched rows) | — | — |
| graph_inference_trigger_enabled / graph_inference_feedback_enabled | False / False | CTO-QUESTION | Gate route for graph-inference results + EIE consumer readiness; init_schema constraints | — |
| observed_association_required | False | False (Odoo-side policy, not interop) | — | — |

**Boot validation** (Ask-First boot.py, sequenced with L-SCHEMA): one engine function validates every enabled interop flag's prerequisites at startup and refuses to start naming the flag and the missing prerequisite (`interop_prereq_missing: <flag> requires <prereq>`); no silent degradation. Engine stays source-agnostic: node names and maps come only from deployment config.

**Cannot be default-on yet (CTO-QUESTION):** relationship/evidence sync and existence constraints need Neo4j Enterprise 5.7+ in production (pending operator action logged 2026-10-30); graph-inference trigger/feedback needs a Gate route and EIE consumer decision.
