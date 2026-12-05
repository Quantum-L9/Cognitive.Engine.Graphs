<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, sce, decision-record, w1]
owner: engine-team
status: active
/L9_META -->

# SCE-W1: CEG decision record for compiler work order D-1 to D-9

This record is the W1 item of the compiler work order. It records evidence and a recommended answer for each owner decision. **It rules nothing.** No answer here is "ruled", and nothing implemented in CEG is read as authorization.

- **Lane.** SCE-W1, under operator D14 = A: CEG accepts compiler work order `l9-semantic-compiler-engine#94` after S4. S4 merged as `0345b07`.
- **Source.** `Quantum-L9/l9-semantic-compiler-engine` `docs/evidence/realization-fidelity-w4/WIT2/WORK-ORDER-CEG.md` @ `668ee6f`, §4 (D-1 to D-9) and §5 W1. The work order was read in full.
- **Evidence revision.** CEG `main` @ `0345b074`. Line numbers below are at that revision. The work order cites CEG at `290e58ab`.
- **Status meanings.**
  - **EVIDENCE-DETERMINED**: CEG's own files settle the answer. The CEG CTO can adopt or reject it on that evidence.
  - **OPERATOR-AUTHORITY-REQUIRED**: evidence cannot settle the answer. It needs the operator.
- **Scope.** Docs only. No code, no W2+ artifact, and no file outside this path.

## Summary

| D | Subject | Recommended answer | Status |
|---|---|---|---|
| D-1 | Canonical product id and versioning family | One product id for the repository; the node id `graph` (v1.1.0) stays the Gate registration id | **OPERATOR-AUTHORITY-REQUIRED** |
| D-2 | `product.archetype_ref` | `l9.node-archetype/worker@1` | EVIDENCE-DETERMINED |
| D-3 | Conformance classes, `profile_refs`, `final_conformance_required` | `[core, capability, runtime, adapter]`; `profile_refs: []`; `final_conformance_required: true` | **OPERATOR-AUTHORITY-REQUIRED** (the `true` commitment only) |
| D-4 | Actions in the conformance subject | The 6 Gate-advertised actions | EVIDENCE-DETERMINED |
| D-5 | Per-action effect class and failure semantics | Table in D-5, with two typed Unknowns | EVIDENCE-DETERMINED |
| D-6 | Port/provider separation (Neo4j, Postgres, scheduler) | Declare concrete providers with no port; add no Protocol in this work order | EVIDENCE-DETERMINED |
| D-7 | Gate SDK commit for the declaration | Keep moving tag `v1`; the identity is the `uv.lock` commit `5c1cfc20…` (v1.3.4), **not** the work order's `bc1c74c0…` (v1.3.2) | EVIDENCE-DETERMINED |
| D-8 | Conformance harness root | `tests/conformance/` | EVIDENCE-DETERMINED |
| D-9 | Action-level state machine | One per-request lifecycle shared by every action; no multi-step domain workflow | EVIDENCE-DETERMINED |

## D-1: canonical product id and versioning family

**Options (work order §4):** the three identities that disagree.

**Ground truth:**

| Identity | Value | Where | What consumes it |
|---|---|---|---|
| Python package | `l9-engine` `0.1.0`, "Domain-agnostic graph-native matching engine" | `pyproject.toml:2-4` | packaging, `uv.lock` |
| Gate node | `graph` `1.1.0`, owner `ceg`, `health_endpoint: /v1/health` | `engine/spec.yaml:15-16`, `:24`, `:27` | Gate `/v1/admin/register` via the SDK (`engine/spec.yaml:11-13`) |
| Deployment project | `cognitive-engine-graphs`, repository `Quantum-L9/Cognitive.Engine.Graphs` | `.l9/deployment.yaml:28-29` | l9-deploy Compose project and container name (`:25-27`) |
| Repository | `Quantum-L9/Cognitive.Engine.Graphs`, `product_kind: node` | `.l9/ci.json` | CI consumer class |
| Topology compile (S2) | repository `Quantum-L9/Cognitive.Engine.Graphs` as `ceg` | `lanes/S2/COMPILE-RECEIPT.md:29` | the existing topology receipt |

**Analysis.** Each identity has a live consumer, so renaming any of them is not a declaration-only change. The node id and version are a Gate contract: Gate routes six actions to node `graph` (`lanes/S2/LOWER-RECEIPT.md:59`). The package version `0.1.0` has never tracked releases. Choosing which identity is canonical decides product naming across Gate, deployment and packaging. That is a product-identity decision, not something evidence settles.

**Recommendation.**
- Declare one canonical product id for the repository, and keep node id `graph` and its version as the Gate registration identity, referenced from the topology rather than renamed.
- Use the node version family (`1.1.0`) as the product version until the operator says otherwise.
- The S2 receipt's repository identity `Quantum-L9/Cognitive.Engine.Graphs` is the anchor that D-1 should agree with (work order §4).

**Status: OPERATOR-AUTHORITY-REQUIRED.** The question for the operator: which string is CEG's canonical product id (for example `l9.ceg`, `cognitive-engine-graphs` or `graph`), and which version family does it carry?

## D-2: `product.archetype_ref`

**Options.** The catalog of admitted node archetypes (`.github` `node_archetypes.yaml`, as admitted in SCE `authority/admitted/.github/node_archetypes.yaml` @ `668ee6f`) has four:
- `semantic-capability@1` (the base);
- `worker@1`;
- `orchestrator@1`;
- `authoritative-state@1`.

**Ground truth:**
- CEG declares no product archetype. The only `archetype:` keys are domain-matching archetypes inside a domain spec (`graph-cognitive-engine-spec-v1.1.0.yaml:1681`).
- CEG is Gate-routed only: `/v1/execute` refuses packets not authored by Gate (`chassis/node_app.py:41`, `:114-117`). The six advertised actions are each one bounded operation (`engine/spec.yaml:51-57`).
- CEG composes no cross-node workflow and resolves no peer URL. That rules out `orchestrator@1`.
- `authoritative-state@1` requires the pattern `l9.pattern/immutable-revisioned-state@1` and "authoritative revisioned state … for multiple Constellation participants". CEG's graph is mutable: `sync` runs `UNWIND MERGE/MATCH SET` (`engine/handlers.py:2132`).
- Whether CEG becomes authoritative for current-state facts is a recommendation that has not been adopted (`DECISION-WORLD-MODEL-OWNERSHIP.md:93-96`, option C).

**Recommendation.** `l9.node-archetype/worker@1`. It brings the base requirements: Gate integration, health, readiness, receipts, and conformance classes core, capability and runtime.

**Status: EVIDENCE-DETERMINED** on CEG as it is today. If the world-model ownership decision later adopts option C, revisit this against `authoritative-state@1`.

## D-3: conformance classes, `profile_refs`, `final_conformance_required`

**Options.**
- `required_classes`: the archetype's minimum `core, capability, runtime` (`node_archetypes.yaml`, base archetype `requires.conformance_classes`), optionally plus `adapter`.
- `profile_refs`: a list of profiles, or empty.
- `final_conformance_required`: true or false.
- The State specimen uses `core, capability, runtime, adapter`, `profile_refs: []` and `true` (SCE `tests/specimens/l9-state-711da68/product-topology.yaml:470-476`). That is State's choice, not a default (work order §4).

**Ground truth:**
- CEG declares none of these. No file in CEG mentions `final_conformance`, `required_classes` or `conformance_driver`.
- CEG has exactly one inbound adapter: the SDK `/v1/execute`, populated by `chassis/handler_registration.py:172-175` (`register_engine_handlers`). That makes `adapter` a class CEG has something to conform against.
- No conformance profile exists in CEG.

**Recommendation.** `required_classes: [core, capability, runtime, adapter]`, `profile_refs: []`, `final_conformance_required: true`.

**Status:**
- **EVIDENCE-DETERMINED** for the class list and `profile_refs`.
- **OPERATOR-AUTHORITY-REQUIRED** for `final_conformance_required: true`. Under ADR-0007 it turns every missing W2–W8 artifact into a refusal, and it commits CEG to owner-authored expected outcomes (W7). That commitment, and its cost, is the operator's to accept.

## D-4: actions in the conformance subject

**Options.** All 10 registered actions, or the 6 Gate-advertised ones.

**Ground truth:**
- **Registered (10):** `match`, `sync`, `admin`, `outcomes`, `resolve`, `health`, `healthcheck`, `health-assess`, `enrich`, `score` (`engine/handlers.py:5682-5693`).
- **Registration:** all 10 are registered with the SDK (`chassis/handler_registration.py:172-175`).
- **Advertised to Gate (6):** `match`, `sync`, `outcomes`, `resolve`, `health-assess`, `score` (`engine/spec.yaml:51-57`).
- **Why the other four are not advertised** (`engine/spec.yaml:36-40`):
  - `enrich` is "NEVER advertised": Gate owns that name for EIE, and Gate will not route it here. It is also dormant behind `enrich_local_writer_enabled = False` (`engine/config/settings.py:1318`).
  - `admin`, `health` and `healthcheck` are "operator/probe surfaces, not collaboration routes".
- **Gate-only ingress:** `/v1/execute` accepts only Gate-authored packets (`chassis/node_app.py:114-117`). So an unadvertised action is unreachable through the declared inbound adapter.

**Recommendation.**
- The conformance subject is the **6 advertised actions**.
- `score` is in the subject with its default-off behaviour: `remote_score_enabled = False` (`engine/config/settings.py:671`), so the expected outcome with the flag off is a refusal.
- `admin`, `health`, `healthcheck` and `enrich` are recorded as registered but outside the subject.
- Liveness and readiness (`/v1/health`, `/v1/ready`) are covered by the runtime class, not as actions.

**Status: EVIDENCE-DETERMINED.**

## D-5: per-action effect class and failure semantics

**Ground truth.** No action declares an effect class anywhere in CEG. The table below is read from the handlers at `0345b074`.

Common to every action:
- The registration wrapper persists the request/response packet pair after the handler finishes (`chassis/handler_registration.py:67-114`, `:175`), backed by an append-only audit table (`engine/packet/packet_store.sql:133-137`). The write is best-effort: a store failure is a warning, never a failed call (`:164-169`).
- Tenant access is checked first (`_validate_tenant_access`, for example `engine/handlers.py:1433`).
- Typed refusals include `ValidationError` (`engine/handlers.py:98`) and `FeatureNotEnabled` (`chassis/errors.py:106`).

| Action | In subject (D-4) | Recommended effect class | Evidence |
|---|---|---|---|
| `match` | yes | read | `engine/handlers.py:1430-1431` "Gate-then-score graph traversal"; no `MERGE`/`CREATE`/`SET` in the handler body (`:1430-2130`) |
| `sync` | yes | write (graph upsert) | `:2131-2132` "Batch UNWIND MERGE/MATCH SET" |
| `outcomes` | yes | write (outcome node and `RESULTED_IN` edge) | `:4668-4669` |
| `resolve` | yes | write (`RESOLVED_FROM` edge) | `:4897-4902` |
| `health-assess` | yes | read | `:5143-5150`, which dispatches only the three health subactions; no write statement in `engine/health/` |
| `score` | yes | read; refusal while `remote_score_enabled` is off | `:5446-5450`; `engine/config/settings.py:671` |
| `admin` | no | mixed by subaction, including destructive (`erase_subject`) | `:2659`; subactions `:2671-3555` |
| `health` / `healthcheck` | no | read | `:5030-5031`, `:5081-5082` |
| `enrich` | no | write; dormant, refuses with `FeatureNotEnabled` while off | `:5275-5280`; `engine/config/settings.py:1318` |

**Typed Unknowns:**
- **U-D5-1:** the call trees of `match` and `health-assess` helpers were not traced exhaustively. "read" holds for the handler bodies only.
- **U-D5-2:** per-action failure semantics beyond the typed refusals above (retryability and idempotency of `sync`, `outcomes` and `resolve` under replay) are not declared anywhere. W5 and W7 must author them as owner-stated expectations, never as a reading of current behaviour.

**Status: EVIDENCE-DETERMINED** for the effect classes, with U-D5-1 and U-D5-2 recorded as typed Unknowns.

## D-6: port/provider separation (Neo4j, Postgres, scheduler)

**Ground truth:**

| Provider | Implementation | Port |
|---|---|---|
| Neo4j | concrete `GraphDriver` (`engine/graph/driver.py:208`) | none |
| Postgres packet store | concrete store (`engine/packet/packet_store.py:280`) | none |
| Scheduler | APScheduler `AsyncIOScheduler` used directly (`engine/gds/scheduler.py:38`) | none |

- Narrow Protocols exist only inside individual features: `GraphStore` (`engine/hoprag/indexer.py:57`), `GraphWriter` (`engine/sync/idea_portfolio.py:212`), and the LLM ports (`engine/traversal/multihop.py:59`, `engine/traversal/pseudo_query.py:117`, `:145`).
- Adding a port is an `engine/**` change, which this work order does not propose (work order §4 D-6).

**Recommendation.**
- Declare the three providers in W3 as concrete providers with **no port abstraction**, stated as such.
- Do not claim separation that does not exist, and add no Protocol under this work order.
- A port lane, if wanted, is a separate engine lane with its own admission.
- Per the work order, D-6 should agree with the S2 receipts. Their declared dependencies are Gate, EIE and Gate_SDK, with none on Topology or Meta (`lanes/S2/LOWER-RECEIPT.md:59-62`).

**Status: EVIDENCE-DETERMINED.**

## D-7: Gate SDK commit for the declaration

**Options.** Keep the moving tag `v1`, or pin a commit in the declaration.

**Ground truth:**
- The manifest names the moving tag `v1` (`pyproject.toml:84`). Policy CEG#266 says that `uv.lock` records the identity and `scripts/validate_sdk_pin.py` enforces it (`pyproject.toml:82-83`; `scripts/validate_sdk_pin.py:1-20`).
- `uv.lock:179-181` resolves `constellation-node-sdk` `1.3.4` at `5c1cfc2049b7d8d762d6a08289b465929d6f732e`.
- `git ls-remote` of `Quantum-L9/Gate_SDK` (2026-12-05) shows `refs/tags/v1` = `v1.3.4` = `5c1cfc20…`, and `refs/tags/v1.3.2` = `bc1c74c06d70126e82eba73c47df8f2f2af4bc2b`.

**Finding.** The work order's rehearsal pin `bc1c74c0…` (§5 W4 and W10) is **v1.3.2**. It is two patch releases behind the commit CEG actually locks. A rehearsal at that pin would exercise an SDK CEG does not ship.

**Recommendation.**
- The declaration keeps `v1`, consistent with CEG#266.
- The SDK identity is the `uv.lock` commit at the declared CEG revision, which today is `5c1cfc2049b7d8d762d6a08289b465929d6f732e`.
- The compiler lane should take `--pin` from CEG's `uv.lock` at the rehearsed SHA instead of `bc1c74c0…`.

**Status: EVIDENCE-DETERMINED.** The pin mismatch is a correction item for the compiler lane (work order §5 W4, W10).

## D-8: conformance harness root

**Constraints (work order §6).** Outside `engine/**`, `chassis/**`, `docs/campaigns/**` and `tests/fixtures/design_packs/l9-org/**`. The driver imports CEG and CEG never imports it.

**Ground truth:**
- No harness root exists. There is no `conformance/` and no `tests/conformance/`.
- `tests/` is already a package: tests import `tests.fixtures…`, for example `tests/integration/test_l9_org_s3_evaluation.py:31-35`. Repository lint, type and pytest configuration already cover it.
- `engine/` and `chassis/` never import `tests/`.

**Recommendation.**
- `tests/conformance/` as the harness root, holding:
  - the W6 harness surface contract;
  - the W7 fixture-case catalog;
  - the W8 driver as `tests.conformance.driver:create_driver`.
- It meets every constraint. It adds no new top-level surface, and it keeps the driver on the test side of the import boundary.
- Driver modules there must not be named `test_*.py`, so pytest's marker policy does not collect them as tests.

**Status: EVIDENCE-DETERMINED.**

## D-9: action-level state machine for `workflow-spec.yaml`

**Ground truth:**
- CEG has no workflow or state-machine declaration, only request-flow prose (`ARCHITECTURE.md:66-90`, whose HTTP path is stale against SDK `/v1/execute`).
- Every action is a single request/response operation, with no persisted multi-step state between calls.
- The executed lifecycle for every action is:
  1. Gate-only ingress check (`chassis/node_app.py:114-117`);
  2. SDK dispatch to the registered handler (`chassis/handler_registration.py:172-175`);
  3. tenant access check (`engine/handlers.py:1433`, and the same at the top of each handler);
  4. handler runs (`chassis/handler_registration.py:70`);
  5. the request and response packets are persisted together, after execution, on success (`:114`), failure (`:103`) and, when `packet_audit_on_cancel_enabled` is on, cancellation (`:78-88`);
  6. result or typed refusal returned.
- Persistence is best-effort. `_persist` logs a store failure as a warning and never fails the call (`chassis/handler_registration.py:164-169`). No ingress audit record exists while the handler runs, and none exists if the process dies mid-execution.

**Recommendation.**
- `workflow-spec.yaml` declares that one per-request lifecycle: `received → ingress_verified → dispatched → executed → (completed | refused)`, with refusals typed by the errors in D-5.
- It applies to all six subject actions.
- No domain workflow is declared, and the spec restates no product invariant (State's pattern, work order §5 W5).

**Status: EVIDENCE-DETERMINED.**

## Open items for the operator

1. **D-1:** which string is CEG's canonical product id, and which version family does it carry?
2. **D-3:** does CEG commit to `final_conformance_required: true`, making birth-closure a required, refuse-or-build closure for CEG?
