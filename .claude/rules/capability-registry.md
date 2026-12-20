---
paths:
  - "engine/**/*.py"
---
# Capability Registry — Do NOT Duplicate

Before building any of these, check if it already exists. Use the existing implementation.

| Capability | File | Key Class/Function |
|-----------|------|-------------------|
| Score clamping [0, 1] | engine/scoring/assembler.py | `_clamp_expression()` |
| Weight-sum validation | engine/handlers.py | `handle_match()` weight check |
| Per-spec weight ceiling (C-22) | engine/config/schema.py | `DomainSpec` cross-reference validation (per match direction) |
| Domain cross-ref validation | engine/config/schema.py | Pydantic model validators |
| Gate null-param checking | engine/gates/compiler.py | `validate_gates()` |
| Traversal bounds | engine/traversal/assembler.py | `validate_traversal()` |
| Param strict mode | engine/traversal/resolver.py | `ValidationError` on failure |
| Score calibration | engine/scoring/calibration.py | `ScoreCalibration` |
| Confidence bounds | engine/scoring/confidence.py | `ConfidenceChecker` |
| Weight feedback loop | engine/scoring/feedback.py | outcome recording + gradient |
| Score normalization | engine/handlers.py | post-query min-max pass |
| Entity resolution | engine/resolution/resolver.py | `EntityResolver` |
| Causal edges | engine/causal/causal_compiler.py | `CausalCompiler` |
| Causal attribution temporal decay | engine/causal/attribution.py | `_apply_temporal_decay()` / `_temporal_decay_factor()` |
| Persona composition | engine/personas/composer.py | trait vector arithmetic |
| Health scoring | engine/health/ | readiness, gaps, enrichment |
| CRM intake | engine/intake/ | scan, compile, impact |
| Pareto scoring | engine/scoring/pareto.py | multi-objective optimization |
| Convergence loop | engine/feedback/convergence.py | `ConvergenceLoop` |
| Label sanitization | engine/utils/security.py | `sanitize_label()` |
| CEG → Gate → EIE egress (the ONLY peer egress) | engine/gate_egress.py | `emit_graph_inference_result()` (CEG sends no `enrich`: the trigger lives in EIE, 2026-11-15) |
| Inference outputs → EIE wire shape | engine/gate_egress.py | `build_inference_outputs()` (0.55 floor, matches EIE) |
| Domain database provisioning | engine/graph/driver.py | `GraphDriver.ensure_database()` (flag: `auto_create_domain_database`) |
| Database-name validation for DDL | engine/utils/security.py | `sanitize_database_name()` — `sanitize_label()` forbids the dashes domain ids use |
| Gate run-time values as `$params` | engine/gates/types/all_gates.py | `BaseGate._bind_param()` / `BaseGate.query_params` |
| Cypher injection scanner (C-009) | tools/cypher_lint.py | `scan_tree()` — AST f-string role classifier |
| Inference rule execution | engine/inference_rule_registry.py | `execute_rule()`, `list_registered_rules()`, `authorized_rules()` (domain's `plugins.inference_rules`) |
| Domain pack admission (generic, fail-closed) | engine/config/loader.py | `withholding_reason()`, `admission_defects()` — no per-domain flags |
| Payload admission against the domain contract | engine/models/payloads.py | `DomainContract.from_spec()`, `admit_payload()` — domain, direction, entity type, outcome type, source system |
| Semantic registry from the domain spec | engine/config/semantic_registry.py | `SemanticRegistry.from_spec()` |
| CEG's own recorded match response, by tenant and `query_id` | engine/packet/packet_store.py | `PacketStore.get_match_response()` -> `RecordedMatch` (None when off, missing, ambiguous or malformed) |
| One candidate's scoring context from a recorded match | engine/feedback/match_scoring_context.py | `scoring_context_for_candidate()`, `contradicts_outcome()`, `fingerprint_with_context()` |
| Outcome written with the scores CEG served | engine/handlers.py | `_outcome_scoring_from_recorded_match()` in `handle_outcomes` (flag: `outcome_fingerprint_from_recorded_match_enabled`) |

Do not add a second outbound client. `engine/gate_egress.py` is the only
CEG → peer egress; Gate resolves the destination from the action.
