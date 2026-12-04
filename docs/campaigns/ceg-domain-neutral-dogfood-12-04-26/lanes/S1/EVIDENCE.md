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

**Spec:** [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) S1, [FIRST-PROOF.md](../../FIRST-PROOF.md).
**Base:** CEG `main` `0c0a3d9` (#667), later merged with `9e3473f` (#668). **Engine diff:** zero
(`git diff origin/main -- engine chassis` is empty).

**Governing projection.** Coding-agent mode was ACTIVE before any change:
`l9.projection/coding-agent-execution@1` `ADMITTED_AND_CURRENT`, bundle `@acbd296b0714`, authority
`origin/main` `7ed3ac561c24`. Source classes observed: L9-AUTH-001/002 (the pack and tests confer no
authority; a graph evaluation is evidence only), L9-UNKNOWN-001 (null-preserving scoring,
non-null `decided` and `finding_state`), L9-EVIDENCE-001 / L9-ASSURANCE-001 (claims bound to exact
bytes and replayable commands).

## Artifacts

| Path | What |
|---|---|
| `tests/fixtures/design_packs/l9-org/spec.yaml` | The pack, `domain.id: l9-org`, `0.1.0-proposed`. SHA-256 `cf83c837fe2171b37f8f1b6712f60f9736f422e4f1e0e7e2d77b37eb48e4e482` |
| `tests/unit/test_l9_org_pack.py` | 14 unit tests: admission, and reasoning through the existing `match` compilation |

**Layout.** The brief named `tests/fixtures/design_packs/l9_org/`. `l9_org` is not a legal tenant
id (`engine/utils/security.py` `validate_tenant_id`), and CEG-009 (`test_domain_pack_shape.py`)
requires `<legal-tenant-id>/spec.yaml` directly under `design_packs/`. The CTO approved
`tests/fixtures/design_packs/l9-org/` (2026-12-04).

## Modelling (lane-local decisions)

| Decision | Choice | Why |
|---|---|---|
| Candidate / query | `Intervention` / `Objective`, bound twice (traversal gate over `ADVANCES` and a property gate) | Action-proof A08 pattern: a foreign objective cannot lend its edge |
| Edge direction | Every gate edge is outbound from the candidate. `DEPENDS_ON` runs downstream→upstream; `BLOCKS` runs finding→capability. | Meaning first; gates stay outbound one-hop (CENSUS GR-4) |
| `executable_now` gate | Exclusion: `NOT EXISTS (candidate)-[:REQUIRES_DECISION]->(d) WHERE d.decided = false`; `decided` is required, non-null | An existing gate type expresses "every required decision is decided"; an unrecorded decision is `false`, never a null that slips past |
| `strategic_unblock` | Same candidates and dimensions, no decision gate | Ranks strategic reach while an owner decision is pending |
| Reach | Bounded pattern comprehension anchored at `candidate`: `RESOLVES→Finding→BLOCKS→Capability` for an **open** finding only, or `DELIVERS→Capability`, then `<-[:DEPENDS_ON*0..3]-`. Distinct capability ids, n/(n+2). At most five hops (`max_hop_hard_cap` 10). | A traversal step yields one row per path and `match` keeps a candidate's best row, so a step cannot count reach |
| Readiness | Null while a required decision is undecided, or when absent or out of range | FIRST-PROOF W1: readiness "becomes known" when the decision is decided |
| Effort | `1 - effort/100`; a declared 0 is a known 1.0; null or out of range is unknown | W4 known zero vs unknown |
| C0 | `intervention_kind: no_intervention`; reach 0, no decision, effort 0 | Modelled abstention candidate (A14 pattern) |
| Source class | `source_class` (`compiled` / `curated`) and `record_ref` on every node | FIRST-PROOF §6; S2 adds edge `evidence_ref` / `source_ref` |
| Relationship endpoints | One `targetedge` endpoint per ontology edge except `ADVANCES` (from `Intervention.objective_id`) | S2 lowers Topology edge records through native relationship-evidence `sync` |

## Verification (2026-12-04)

| Check | Result |
|---|---|
| `tools/validate_domain.py --complete tests/fixtures/design_packs/l9-org/spec.yaml` | `[PASS] native-admission: Domain 'l9-org' admitted (0.1.0-proposed)` |
| `tools/validate_domain.py --dry-run` on the pack | `NO PACK REFUSED` |
| `pytest tests/unit/test_l9_org_pack.py` | 14 passed |
| `pytest tests/unit/test_l9_org_pack_audit.py` (auditor's, incl. 2 real-Neo4j) | 5 passed |
| Every non-integration test touching the design-pack root (69 files) | all passed |
| `make validate`, `make check` | exit 0 |
| Full suite | **NOT RUN** (refused by the local execution gate; CI owns it) |

**Real-Neo4j replay** (`neo4j:5.18-enterprise`, native `sync` then `match`, two match-consumer flags
on in the process only). The script is `lanes/S1/replay_real_neo4j.py` at commit `09ce4f7`
(`git show 09ce4f7:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S1/replay_real_neo4j.py`);
it was removed from the PR to meet the 1000-line review limit. Toy graph: `cap-d → cap-c → cap-b →
cap-a`; `f-1` (open) and `f-2` (closed) both block `cap-a`; C1 resolves `f-1` and requires `dq-3`
(undecided); C2 delivers `cap-e`; C3 resolves only `f-2`; C0 is no intervention.

| Direction | Observed order (score; readiness known?) |
|---|---|
| `strategic_unblock` | C2 0.5667, C0 0.5, C1 0.4833 (reach 0.667 known; readiness **unknown** behind dq-3), C3 0.4 (reach **0**) |
| `executable_now` | C2 0.5667, C0 0.5, C3 0.4; C1 **excluded** (diagnostic row, no score) |
| `executable_now`, `dq-3` decided | C1 0.6333 (readiness now known), C2 0.5667, C0 0.5, C3 0.4 |

Synthetic facts; a mechanism demonstration, **not** a graph-derived evaluation of C0–C3 or S3 evidence.

## Materially different reasoning (the acceptance)

`test_l9_org_pack.py` compiles both packs through `handle_match` with a capturing driver. The L9
match carries candidate-anchored bounded multi-hop reach (distinct capabilities behind open
findings or deliveries) and a gate on an organizational decision state that `executable_now` has
and `strategic_unblock` does not; readiness is null behind an undecided decision. The commercial
`action-proof` match has no variable-length pattern, no `NOT EXISTS` gate and one direction.
Vocabulary disjointness is asserted as supporting evidence only.

## Edits outside the original write paths (CTO answers 2026-12-04)

Each test pins the exact set of served design packs; adding any admitted pack changes it.

| File | Edit |
|---|---|
| `tests/unit/test_domain_neutrality_acceptance.py` | `"l9-org"` in the served list; `structural_property_defects` on it is `[]` |
| `tests/unit/test_graphonly_field.py` | Main digest over the named main packs; `MAIN_GATE_SCORING_SHA256` unchanged |
| `tests/unit/test_legacy_pack_serving_boundary.py` | `"l9-org"` in `SERVED_PACKS` (also exercised by the servable-pack match test) |
| `tests/unit/test_extension_capture.py` | `MAIN_DESIGN_PACKS_SHA256` unchanged over main's packs; `l9-org` pinned separately (`910b8764…a348`) |
| `tests/unit/test_outcome_vocabulary_required.py` | `"l9-org": None` (feedback loop off; no outcome label) |

No existing pack's digest or value was re-pinned. The pack is not dormant: it is proposed, not retired.

## AUDIT findings on `657a64b` (CTO directive 2026-12-04)

| Finding | Fix |
|---|---|
| **A1.** Reach counted capabilities behind **closed** findings. | Pack only: the finding route filters `finding_state = 'open'`, which is required and non-null. Lane test `test_reach_counts_only_capabilities_behind_open_findings`; C3 has reach 0 in the replay. |
| **A2.** The branch rewrote the FIRST-PROOF §7 claim rule so incremental leverage alone counted. | `FIRST-PROOF.md` is main's bytes (frozen by #668). SUCCESSOR S4 cites arm iv and the replacement / incremental comparisons from `lanes/VERIFY/QUESTIONS.md` §1, §4, reported alongside the §7 verdict without changing it; Track C and DECISION §5.3 gate on that verdict. |

`tests/unit/test_l9_org_pack_audit.py` and `lanes/S1/AUDIT.md` are the auditor's bytes (commit `5247d15`).

## Not done in this lane

- FIRST-PROOF §4 pre-registration is the verifier's (#668, `lanes/VERIFY/`); not touched here.
- Out of scope: S2 lowering, S3 evaluation, flag defaults, production publication, other repositories.
- Observed, not edited: DEPENDENCY-ORDER Track B and OD-4 still describe GAP-4 as startable any
  time; operator decision D5 deferred it until after S4.
