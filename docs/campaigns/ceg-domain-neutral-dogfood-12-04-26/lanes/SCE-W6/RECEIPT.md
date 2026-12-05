<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, sce, w6, conformance]
owner: engine-team
status: active
/L9_META -->

# SCE-W6: CEG invariant catalog and harness surface contract

This is work order item W6: the CEG analogs of the State specimen's `invariants.yaml` and `contracts/STATE_HARNESS_SURFACE.yaml`.

- **Spec:** `Quantum-L9/l9-semantic-compiler-engine` `docs/evidence/realization-fidelity-w4/WIT2/WORK-ORDER-CEG.md` §5 W6, and the SCE-W1 decision record (`lanes/SCE-W1/DECISION-RECORD.md`, merged `a591f90`).
- **Base:** CEG `main` @ `09dad3c1`.
- **Scope:** declarations, the D-8 harness code they name, and their check. No engine or chassis change.

## Files

| File | Purpose |
|---|---|
| [`invariants.yaml`](../../../../../invariants.yaml) | 56 asserted laws and 1 excluded (`l9.ceg.invariants/v1`, revision `l9.ceg.root/invariants@v1`) |
| [`contracts/CEG_HARNESS_SURFACE.yaml`](../../../../../contracts/CEG_HARNESS_SURFACE.yaml) | `l9.harness-surface/v1`: 1 control, 1 observation |
| [`contracts/CEG_HARNESS_CONTRACTS.yaml`](../../../../../contracts/CEG_HARNESS_CONTRACTS.yaml) | Request and result shapes for those entries |
| [`tests/conformance/harness.py`](../../../../../tests/conformance/harness.py) | The code the harness `implementation_ref`s name, under the D-8 root |
| [`tests/unit/test_ceg_invariant_catalog.py`](../../../../../tests/unit/test_ceg_invariant_catalog.py) | The acceptance check |

The layout follows the specimen: the catalog sits at the repository root, and the harness surface sits under `contracts/`. The contract registry globs only `contracts/contract_*.yaml` (`tests/contracts/test_contract_registry.py:38`, `tools/contract_report.py:39`), so the new `contracts/CEG_*.yaml` files do not collide with it.

## Laws: only what a CEG source states verbatim

- **Sources.** Each MUST contract's `postconditions` (`contracts/contract_NN.yaml`) gives 56 candidates, `CEG-C<nn>-<k>`. CONTRACT-18 is SHOULD, so it is omitted.
- **Excluded: `CEG-C13-3`**, "10 gate types, 13 scoring computations". It is recorded under `excluded`, not asserted, because the engine contradicts it: `ComputationType` (`engine/config/schema.py`) has 15 members, and `AGENTS.md`'s 2026-11-26 correction says the same. Codex raised this on #681. The test fails once the contradiction no longer holds. Correcting `contracts/contract_13.yaml` is a contract change outside this lane. `engine/packet/packet_store.sql:135` "AUDIT LOG (append-only, immutable)" gives `CEG-AUDIT-001`.
- **Source block.** Every law carries `source {path, pointer?, line, digest}`. The digest is sha256 over the source file's raw bytes.
- **verified_by.** Every law names the test that already verifies it: the contract's `verification.test`, or `tests/unit/test_packet_store_ddl.py::TestPacketStoreDdlFreshSchemaUnchanged::test_audit_log_stays_append_only`.
- **verification_class** follows that test:
  - 55 laws are `static_inspection`, because their tests inspect source without running the engine.
  - `CEG-C17-3` ("Performance <200ms p95") is `external_runtime_evidence`, because `TestContract17TestRequirements` only checks that test files exist.
  - No law is `fixture_replay`, because no CEG fixture case cites one yet. That is W7.
- **Not asserted:** anything read from behaviour.

## Acceptance: entries verify against their declared sources on raw bytes

**CEG check.** `tests/unit/test_ceg_invariant_catalog.py`, 120 tests, all passing. Every MUST postcondition is either asserted or excluded. Per law:
- The source file's raw-bytes digest equals `digest`.
- For a YAML source, the value at `pointer` equals `statement` verbatim. For the SQL source, the raw bytes of `line` contain it.
- `verified_by` resolves to an existing test.

**Compiler check.** `l9-semantic-compiler-engine` @ `e0f9e67`, run outside the CEG tree:
- It calls `passes.fixture_lowering._verify_law` for every law. That is the same raw-bytes check birth-closure applies to a W7 `law_index` entry.
- It calls `passes.harness_surface.harness_surface_violations` against `harness_surface.schema.yaml` (sha256 `e7182ace…7b`, the same schema the State specimen names), with the D-4 subject as the interface actions.

| Check | Result |
|---|---|
| `law_index` entries verified (`_verify_law`, `product_invariant`) | **56 / 56**, 0 refused |
| `invariants.yaml` raw-bytes digest | `sha256:58311e34e7bd7775808b23a95ee983cfb2bff997607e2f600bb0f2a018ee6ca9` |
| Harness surface violations (every declared semantic rule, code existence included) | **0** |
| `contracts/CEG_HARNESS_SURFACE.yaml` raw-bytes digest (for W3 `conformance.harness_surface_ref`) | `sha256:536919757d32ab15f52e226355d1c134f3736b8b58804b9b8e13535e1975178a` |

**Limit.** W4's RepositorySpec is not in CEG yet. So the compiler check resolved the catalog through a scratch RepositorySpec stand-in with one authoritative source: coordinate `l9.ceg/invariants.yaml` → `invariants.yaml`. That stand-in is not committed. A full `birth-closure` run waits on W2–W5 and W7–W8 (work order §5).

## Harness surface: derived from D-4 and D-5

| Entry | Kind | Why |
|---|---|---|
| `urn:l9:ceg:harness:observation:GateRegistration:1.0` | observation | It reads the 6 advertised actions (`engine/spec.yaml`, D-4) and every registered action (`ACTION_HANDLERS`). |
| `urn:l9:ceg:harness:control:FeatureFlag:1.0` | `internal_setup` | It sets `remote_score_enabled`, the one flag a subject action's declared outcome depends on: `score` refuses while it is off (D-4, D-5). |

**Typed Unknowns:**
- **`product_ref: unknown:D-1`** in both files. The canonical product id is operator-pending (D-1). The URNs use the Gate owner label `ceg` (`engine/spec.yaml`), not a product id.
- **U-W6-1:** an observation of the request/response packet pair the registration wrapper persists (D-5). It needs a packet-store read, and that store has no port (D-6).
- **U-W6-2:** a `fault_injection` control for that best-effort persistence. It needs a `target_port_ref`, and CEG declares none (D-6).
- **D-3:** `final_conformance_required` is not touched here. That belongs to W3.

**Lane decision:** the harness code lives in `tests/conformance/harness.py` under the D-8 root, because the schema requires each `implementation_ref` to name existing code. The file is not named `test_*`. The W8 driver is still separate.
