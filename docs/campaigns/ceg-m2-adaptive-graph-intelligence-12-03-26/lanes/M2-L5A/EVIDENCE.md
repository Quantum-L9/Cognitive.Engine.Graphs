<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, evidence, m2-l5a, knownness]
owner: engine-team
status: active
/L9_META -->

# M2-L5A — evidence (unknown, known-zero and null-pass evidence, M2-P04)

Spec: [SPEC.md](SPEC.md). Census row: [CENSUS.md, M2-P04](../../CENSUS.md).

## Run coordinates

| Coordinate | Value |
|---|---|
| Base | `origin/main` @ `13eb75c` (contains M2-L6, #657) |
| Pack | `tests/fixtures/test_only_packs/synthneutral/spec.yaml` as committed (r9), unchanged |
| Neo4j / driver | `neo4j:5.18-enterprise` (testcontainers, disposable); `neo4j` driver 5.28.8; Python 3.12.13 |
| Tests | **I** = `tests/integration/m2_knownness/test_knownness_real_graph.py` (3); **U** = `tests/unit/test_m2_p04_knownness.py` (9) |
| Tests first | I and U committed at `d6188cd` before the engine change. The marker and compiler tests failed there (the flag and `last_null_pass_candidate_props` did not exist); the two characterizations passed, as they pin today. |

## Change (flag `match_null_pass_gate_marker_enabled`, default **False**)

| File | Change |
|---|---|
| `engine/config/settings.py` | the flag (one field) |
| `engine/gates/compiler.py` | `compile_all_gates` records, for each top-level gate whose effective null behaviour is PASS, the candidate properties its null wrap covers (`_record_null_pass`, called inside `_wrap_null_semantics` with the operands the wrap itself uses). Read-only property `last_null_pass_candidate_props`. The compiled WHERE text is unchanged. |
| `engine/handlers.py` | `_attach_null_passed_gates` (new helper) and one call in `handle_match` after the consumer fields, with the flag on. No existing signature changed. |
| `docs/FEATURE_GATES.md` | one section, "Null-pass gate marker" |

`engine/gates/null_semantics.py` is unchanged; the recording reads the same `NullBehavior`
the wrap uses. No DomainSpec schema change and no response-model change: the row is the
existing dict the consumer fields are written into.

## Gaps → tests (L5A-5)

| Gap | Test | Result |
|---|---|---|
| 1 — known zero vs unknown | I `test_p04_conflicting_and_known_zero_inputs_are_distinguishable_in_the_match_row` | **Distinguishable** with `match_consumer_knownness_missing_evidence_enabled` on. `st-zero` (observed 0): `dimension_known` true, contribution `load_headroom 0.0`, `missing_evidence []`. `st-absent`: `dimension_known` false, no contribution, `missing_evidence ["load_headroom"]`. Both score 0.0. |
| 2 — conflicting evidence | same test (characterization of P04-(2), post-fix assertion in its docstring) | **Not distinguishable today.** `st-conflict` (observed 300, contradicted by an enriched 800 that precedence refuses) is equal, field by field apart from identity and rank, to its uncontested twin `st-plain` (observed 300). No row key mentions a conflict. |
| 3 — null-pass gate | I `test_p04_a_null_passed_gate_is_named_in_the_row_with_the_marker_on`, I `test_p04_the_marker_changes_no_candidate_score_or_order`; U `test_the_compiler_records_the_candidate_properties_a_pass_gate_lets_through_when_null[operands,legacy]`, U `test_recording_does_not_change_the_compiled_where_clause[operands,legacy]` (pins the clause `main` 13eb75c compiles, byte for byte; audit finding on #658, auditor test `tests/unit/test_audit_m2_l5a_knownness.py`), U `test_a_new_compilation_resets_the_record`, U `test_the_marker_flag_is_a_bool_that_defaults_off_and_is_documented`, U `test_a_pass_subgate_is_attributed_to_its_enclosing_composite[AND,OR]` | See "Null-pass gate marker" below. |
| 4 — health known zero | U `test_health_counts_a_known_zero_as_populated_like_any_value` (characterization) | `is_populated` is true for 0 and for 300 and false only when absent (`engine/health/field_analyzer.py:49`). `FieldHealth` has no known-zero or conflict field. Health is unchanged. |

**Null-pass gate marker (gap 3).**
- With the request `load 0`, `st-absent` passes `load_threshold` only because its `max_load` is
  null, and its row carries `null_passed_gates: ["load_threshold"]`.
- `st-zero` (0 >= 0), `st-conflict` and `st-plain` carry `[]`.
- Flag off: no row has the key.
- Flag on: the candidates, scores and order are identical to flag off (conflict and plain at
  the independent oracle `0.5·log 301/log 1001`, then absent and zero at 0.0). Every other
  byte of every row is identical too.

## Existing tests (L5A-4)

All pass unchanged; 461 passed together with I and U:
- unit:
  - `tests/unit/test_gate_compiler.py`
  - `tests/unit/test_gates_all_types.py`
  - `tests/unit/test_match_gate_row_scope.py`
  - `tests/unit/test_ag04r_consumer_fields.py`
  - `tests/unit/test_wave1_invariants.py`
  - `tests/unit/test_parameter_resolver.py`
  - `tests/unit/test_a6_match_acceptance.py`
  - `tests/unit/test_domain_neutrality_acceptance.py`
- property: `tests/property/test_gates_property.py`
- integration:
  - `tests/integration/test_null_semantics.py`
  - `tests/integration/test_temporal_sync_match.py`
  - `tests/integration/action_graph/` (every file, the AG-04/AG-04R consumer contract on a real
    Neo4j)
- other:
  - `tests/contracts/test_contracts.py` (flag discipline included)
  - `tests/test_handlers.py`

Nothing is skipped, xfailed or weakened, and no default changed. `make validate` and
`make check` pass at the lane head (PR body).

## Conflict carrier: open cross-owner contract (gap 2)

- **What is missing.** Sync has no way to say "this value is contested", so match cannot
  say it either.
  - Today precedence silently keeps the observed value, and the refused enriched value
    leaves no trace on the node.
  - EIE's field evidence distinguishes conflict internally (roadmap; EIE
    `app/engines/convergence/field_evidence.py`, not read in this lane), but nothing about
    it reaches CEG.
- **Owner.** The two-writer sync contract owners, jointly EIE (sender, graph-sync intents)
  and CEG (`engine/sync/row_contract.py` admission and the match consumer fields).
- **What EIE would need to send.** A per-field conflict marker beside `F_provenance` (for
  example `F_state: conflicting`), with the competing values or a reference to them, under
  the same versioning as the value.
- **What CEG would then need to do:**
  - store that marker without letting it overwrite an observed value;
  - project it as known-but-conflicting in the match row (for example `conflicting_evidence`);
  - keep the contribution from reading as uncontested support.
- **Status.** A contract decision for the CTOs before any engine lane.

## Not claimed

- A null-passed subgate is marked only under its enclosing top-level composite (review on
  #658; U `test_a_pass_subgate_is_attributed_to_its_enclosing_composite[AND,OR]`). For an OR
  composite the marker does not claim the null was what let the candidate through.
- A null request parameter is not marked; it is the caller's own input.
- Rows appended by the gate-exclusion diagnostic carry no marker.
- No health change. No default activation.
