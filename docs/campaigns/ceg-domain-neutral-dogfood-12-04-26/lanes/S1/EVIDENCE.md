<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, lane-s1, evidence]
owner: engine-team
status: active
/L9_META -->

# Lane S1 — L9 reference domain pack: evidence

**Spec:** [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) S1 and [FIRST-PROOF.md](../../FIRST-PROOF.md).
**Base:** CEG `main` `0c0a3d9` (#667). **Engine diff:** zero. `git diff origin/main -- engine chassis`
is empty.

**Governing projection.** Coding-agent mode was ACTIVE for this workspace before any change.
Projection `l9.projection/coding-agent-execution@1` was `ADMITTED_AND_CURRENT`, bundle
`@acbd296b0714` at authority `origin/main` `7ed3ac561c24`. Views read: `authority_model`,
`contracts` and `invariants`.

The lane observed these source classes:
- **L9-AUTH-001/002** (authority boundary). The pack and tests confer no authority. A graph
  evaluation is evidence only (FIRST-PROOF §3).
- **L9-UNKNOWN-001** (unknown stays unknown). This is the reason for the null-preserving
  scoring expressions and the non-null `decided`.
- **L9-EVIDENCE-001 / L9-ASSURANCE-001.** Claims below are bound to exact bytes and to
  replayable commands.

## Artifacts

| Path | What |
|---|---|
| `tests/fixtures/design_packs/l9-org/spec.yaml` | The pack, `domain.id: l9-org`, `0.1.0-proposed`. SHA-256 `3903bb74514d2efc17e5b5cdd6835ce700aef4ba574287e15bfe79f6d67ef3dd` |
| `tests/unit/test_l9_org_pack.py` | 14 unit tests: admission, plus reasoning through the existing `match` compilation |
| `lanes/S1/replay_real_neo4j.py` | Replay on a disposable real Neo4j through native `sync` and `match`. Evidence only, not a test. |

**Layout.** The brief first named `tests/fixtures/design_packs/l9_org/`. Two rules refuse that:
- `l9_org` is not a legal tenant id: underscores are refused by `engine/utils/security.py`
  `validate_tenant_id`, and native admission refuses `domain.id: l9_org`.
- `tests/unit/test_domain_pack_shape.py` (CEG-009) requires each child of `design_packs/` to
  be `<legal-tenant-id>/spec.yaml`, and the directory name is the tenant lookup key (A05).

An interim nested layout (`l9_org/l9-org/spec.yaml`) passed admission but failed 7 shape tests.
The CTO approved the write path `tests/fixtures/design_packs/l9-org/` (CTO answer 2026-12-04),
and the pack now lives there.

## Modelling (lane-local decisions)

| Decision | Choice | Why |
|---|---|---|
| Candidate / query entity | `Intervention` is the candidate. `Objective` is the query entity, bound twice: a traversal gate over `ADVANCES` and a property gate. | Same double binding as action-proof A08, so a foreign objective cannot lend its edge |
| Edge direction | Every gate edge is outbound from the candidate: `ADVANCES`, `REQUIRES_DECISION`. `DEPENDS_ON` runs downstream→upstream. `BLOCKS` runs finding→capability. | Meaning first. Gates stay outbound one-hop (CENSUS GR-4) |
| `executable_now` decision gate | Exclusion gate: `NOT EXISTS (candidate)-[:REQUIRES_DECISION]->(d) WHERE d.decided = false`. `decided` is `required, nullable: false`. | "Every required decision is decided", expressed with an existing gate type. Because `decided` is non-null, an unrecorded decision is `false`, never a null that would slip past the gate |
| `strategic_unblock` | The same dimensions and candidates, without the decision gate | Ranks an intervention for strategic reach while it waits on an owner decision |
| Reach | The `downstream_reach` scoring expression is a bounded pattern comprehension anchored at `candidate`. It runs `RESOLVES→Finding→BLOCKS→Capability` for an **open** finding only (`finding_state` is required and non-null), or `DELIVERS→Capability`, then `<-[:DEPENDS_ON*0..3]-` to dependents. It counts distinct capability ids and returns n/(n+2). Five hops at most, under `max_hop_hard_cap` 10. | A traversal *step* yields one row per path, and `match` keeps a candidate's best row, so a step cannot count reach. The comprehension is still candidate-anchored and bounded. |
| Readiness | Null while any required decision is undecided, or when absent or out of range | FIRST-PROOF W1: the readiness dimension "becomes known" when the decision is decided |
| Effort | `1 - effort/100`. A declared 0 is a known 1.0. Null or out of range is unknown. | W4 known zero vs unknown |
| C0 | `intervention_kind: no_intervention`. Advances the objective, reaches nothing, needs no decision, effort 0. | A modelled abstention candidate (A14 pattern) |
| Source class | `source_class` (`compiled` / `curated`) and `record_ref` on every node | FIRST-PROOF §6 curated vs compiled. S2 adds edge `evidence_ref` / `source_ref`. |
| Relationship endpoints | One `targetedge` endpoint per ontology edge except `ADVANCES` (written from `Intervention.objective_id`) | S2 lowers Topology edge records through native relationship-evidence `sync` |

## Verification (commands and observed results, 2026-12-04)

| Check | Command | Result |
|---|---|---|
| Complete native admission | `.venv/bin/python tools/validate_domain.py --complete tests/fixtures/design_packs/l9-org/spec.yaml` | `[PASS] native-admission: Domain 'l9-org' admitted (0.1.0-proposed)` |
| Strict scoring dry run | `.venv/bin/python tools/validate_domain.py --dry-run tests/fixtures/design_packs/l9-org/spec.yaml` | `NO PACK REFUSED` |
| Lane tests | `.venv/bin/python -m pytest tests/unit/test_l9_org_pack.py -q` | 14 passed |
| Neighbouring groups | `pytest` over `test_observed_association_schema`, `test_wave1_invariants`, `test_native_strict_compatibility`, `test_declared_node_identity`, `test_domain_neutrality_acceptance`, `action_graph/test_action_proof_admission`, `test_spec_extract_scope` | all passed |
| Design-pack shape | `pytest tests/unit/test_domain_pack_shape.py` | passed at `tests/fixtures/design_packs/l9-org/` |
| Served design-pack inventories | `pytest tests/unit/test_graphonly_field.py tests/unit/test_domain_neutrality_acceptance.py` | passed after the two CTO-approved edits below |
| `make validate` | | exit 0 |
| `make check` | ruff, ruff format, mypy, cypher-lint | exit 0 |
| Full suite | | **NOT RUN** (refused by the local execution gate; CI owns it) |

### Real-Neo4j replay (illustrative toy graph, not the S2 snapshot)

`PYTHONPATH=. uv run python docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S1/replay_real_neo4j.py`
runs on `neo4j:5.18-enterprise` with `match_consumer_knownness_missing_evidence_enabled` and
`match_gate_exclusion_diagnostics_enabled` on, in the replay process only.

Toy graph:
- `cap-d → cap-c → cap-b → cap-a` (`DEPENDS_ON`);
- `f-1` (open) and `f-2` (closed) both `BLOCKS cap-a`;
- C1 `RESOLVES f-1` and `REQUIRES_DECISION dq-3` (`decided: false`);
- C2 `DELIVERS cap-e`;
- C3 `RESOLVES f-2`, the closed finding;
- C0 is no intervention.

| Direction | Observed order (score; readiness known?) |
|---|---|
| `strategic_unblock` | C2 0.5667 (yes), C0 0.5 (yes), C1 0.4833 (**no**: reach 0.667 known, readiness unknown behind dq-3), C3 0.4 (yes; reach **0**) |
| `executable_now` | C2 0.5667, C0 0.5, C3 0.4. C1 is **excluded**: its diagnostic row has no score. |
| `executable_now` after `dq-3.decided = true` | C1 0.6333 (readiness now known), C2 0.5667, C0 0.5, C3 0.4 |

C1's reach of 4 is cap-a plus three dependents through three `DEPENDS_ON` hops. C2's reach of 1 is
cap-e. C3's reach is 0: it resolves only the closed `f-2`, and a closed finding blocks nothing
(AUDIT A1). The decision flip shows the W1 consequence shape: C1 passes the gate, and its readiness
becomes known. These rows are a mechanism demonstration on synthetic facts. They are **not** a
graph-derived evaluation of C0–C3 and not S3 evidence.

## Materially different reasoning (the acceptance)

`tests/unit/test_l9_org_pack.py` compiles both packs through `handle_match` with a capturing
driver and asserts:
- The L9 match carries candidate-anchored bounded multi-hop reach (`DEPENDS_ON*0..3` behind
  `RESOLVES/BLOCKS` or `DELIVERS`). It counts distinct capabilities, not paths.
- The L9 match carries a gate on an organizational decision state: the exclusion on
  `REQUIRES_DECISION` with `decided = false` as a bound boolean. `executable_now` has it and
  `strategic_unblock` does not.
- The readiness dimension is null behind an undecided required decision.
- The commercial `action-proof` match has no variable-length pattern and no `NOT EXISTS` gate,
  and it has a single direction.

Vocabulary disjointness (labels, edge types, scored properties) is asserted as supporting
evidence only.

## Edits outside the original write paths (CTO answer 2026-12-04)

Both tests pin an inventory of every served design pack. Adding any admitted pack changes both
by construction. The CTO extended the lane paths to exactly these two edits:

| File | Edit | Rationale |
|---|---|---|
| `tests/unit/test_domain_neutrality_acceptance.py` | `"l9-org"` added to the expected served-pack list in `test_served_packs_declare_every_structural_property_they_use` | The pack is served. The loop now also checks its structural property declarations; `structural_property_defects` on `l9-org` is `[]`. |
| `tests/unit/test_graphonly_field.py` | The main-identity digest is computed over the explicitly named set `MAIN_DIGEST_PACKS = (freight-matching, mortgage-brokerage, plasticos)`, which are the packs served on main. `MAIN_GATE_SCORING_SHA256` is **unchanged**. | The test keeps meaning "identical to main". `l9-org` is still covered by `test_setting_graphonly_changes_no_gate_or_scoring_cypher`. |

A second CTO answer on 2026-12-04 extended the paths to three more served-pack inventories.
Codex found the first; a sweep of every non-integration test touching the design-pack root found
the other two, and CI "Analyze (central Core)" on `0d19822` failed on exactly these three.

| File | Edit | Rationale |
|---|---|---|
| `tests/unit/test_legacy_pack_serving_boundary.py` | `"l9-org"` added to `SERVED_PACKS` | The served set is exact. `l9-org` is now also run through `test_previously_served_pack_is_unaffected` and the handle_match test for every servable pack. |
| `tests/unit/test_extension_capture.py` | `MAIN_DESIGN_PACKS_SHA256` is unchanged and still taken over main's three packs (`MAIN_DIGEST_PACKS`). `l9-org`'s flag-off sync Cypher is pinned on its own in `ADMITTED_SINCE_SHA256` (`910b8764…a348`). The served set must equal the union. | Nothing is loosened: the main digest is unchanged, and the new pack gets its own exact value instead of a wildcard. |
| `tests/unit/test_outcome_vocabulary_required.py` | `"l9-org": None` added | The true value: the feedback loop is off and no outcome label is declared. |

The pack was not made dormant: it is proposed, not retired.

## AUDIT findings on `657a64b` and their fixes (CTO directive 2026-12-04)

| Finding | Fix |
|---|---|
| **A1.** `downstream_reach` counted capabilities behind **closed** findings. | Pack only. The finding route of the reach comprehension now filters `WHERE blocker.finding_state = 'open'`. `finding_state` is `required, nullable: false`, so a closed blocker is never counted and an unrecorded one is never silently dropped. Lane test `test_reach_counts_only_capabilities_behind_open_findings`. On the real-Neo4j replay, C3 (resolves only a closed finding) has reach 0. Engine diff stays zero. |
| **A2.** The branch rewrote the FIRST-PROOF §7 claim rule so that incremental leverage alone counted as demonstrated leverage. | `FIRST-PROOF.md` is restored to main's bytes, which the verifier's pre-registration (#668) froze. SUCCESSOR S4 cites arm iv and the replacement and incremental comparisons from `lanes/VERIFY/QUESTIONS.md`, reported alongside the §7 claim-rule verdict and not changing it. DEPENDENCY-ORDER Track C and DECISION §5.3 gate on that verdict. |

The brief's "FIRST-PROOF §7 gains the replacement vs incremental arms" amendment is therefore
carried by the verifier's `lanes/VERIFY/QUESTIONS.md` §1 (arms) and §4 (comparisons and verdicts), not by an edit to FIRST-PROOF.

## Not done in this lane (by scope)

- **FIRST-PROOF §4 pre-registration.** It is the independent verifier's (decision D2), landed on
  main in #668 (`lanes/VERIFY/`). This lane does not author it and does not touch `lanes/VERIFY/`.
- **Out of scope:** S2 lowering, S3 evaluation, any flag default, any production publication,
  any other repository.
- **Observed and not edited (outside the brief's amendment list):**
  - DEPENDENCY-ORDER Track B still says the GAP-4 lane "can start any time". Operator decision
    D5 deferred GAP-4 until after S4.
  - Its OD-4 row likewise predates D5.
