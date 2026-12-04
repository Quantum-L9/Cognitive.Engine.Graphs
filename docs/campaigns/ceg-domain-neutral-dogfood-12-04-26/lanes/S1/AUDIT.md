<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, lane-s1, audit]
owner: engine-team
status: active
/L9_META -->

# Lane S1 — independent audit

**Subject:** PR #670, head `657a64bd46f779a931c82e0d7d008b6beb6e8e9c` (base `0c0a3d9`). This supersedes the audit of `0d19822`; since then the PR adds three CTO-approved inventory edits and an EVIDENCE.md note.
**Spec audited against:** [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) S1, the operator direction of 2026-12-04, the CTO scope note (pack at `tests/fixtures/design_packs/l9-org/`; the only out-of-path edits allowed are `l9-org` in the served list of `test_domain_neutrality_acceptance.py` and the named main-pack digest set in `test_graphonly_field.py`), and the verifier pre-registration `lanes/VERIFY/` (PR #668, on `main`).
**Governing projection:** `l9.projection/coding-agent-execution@1`, `ADMITTED_AND_CURRENT`, bundle `@acbd296b0714`. Source classes used: L9-VALIDATION-001 and L9-CORRECTNESS-001 (the audit observes only, and judges against the spec rather than the candidate); L9-ADMISSION-001; L9-UNKNOWN-001.
**Findings as tests:** [`tests/unit/test_l9_org_pack_audit.py`](../../../../../tests/unit/test_l9_org_pack_audit.py). The auditor owns it, and the builder does not edit it.

## Verdict: FAIL (2 findings)

| # | Finding | Failing test(s) | Fix belongs to |
|---|---|---|---|
| A1 | `downstream_reach` counts capabilities behind a **closed** finding as unblocked. The pack's own semantics say "an open finding blocks a capability", and `Finding.finding_state` exists. On real Neo4j, an intervention that resolves only a closed finding scores reach `0.3333` where it should score `0`. This distorts the domain semantics and inflates the reach of interventions that resolve stale findings. | `test_a1_reach_through_a_finding_only_counts_open_findings` (unit), `test_a1_real_graph_resolving_a_closed_finding_unblocks_nothing` (integration) | S1 builder (pack expression) |
| A2 | The S1 branch rewrites the FIRST-PROOF §7 claim rule so that **incremental leverage alone** (iv beats ii) counts as "demonstrated leverage" for Track C/E. The verifier's pre-registration, already on `main`, fixes the §7 verdict as "leverage demonstrated only if X = iii beats both i and ii" and says "replacement and incremental are reported alongside it and do not change it". After merge the two documents contradict each other. The lane being evaluated cannot relax a pre-registered criterion. The branch also does not carry the pre-registration that the S1 exit criterion requires. | `test_a2_verifier_pre_registration_is_committed_on_this_tree`, `test_a2_first_proof_claim_rule_matches_the_pre_registered_verdict_rule` | Cross-lane: raised to the CTO as a CTO-QUESTION. Either revert the §7 verdict rule to the pre-registered one, or have the verifier re-pre-register. |

## Checks that passed (observed, 2026-12-04)

| Check | Evidence |
|---|---|
| Zero `engine/` and `chassis/` diff | `git diff --stat origin/main...0d19822 -- engine chassis` is empty |
| Pack bytes | `sha256 d1dda2d3…ab112844`, equal to the pinned `FIXTURE_SHA256` |
| Native admission | `tools/validate_domain.py --complete` gives `[PASS] native-admission: Domain 'l9-org' admitted (0.1.0-proposed)`. The runtime `DomainPackLoader` serves the pack from `DESIGN_PACKS_ROOT`. The `-proposed` stage refuses publication. |
| Out-of-path test edits | Only the two CTO-approved edits. `MAIN_GATE_SCORING_SHA256` is unchanged and is still computed over the three main packs. |
| Lane test group | `test_l9_org_pack.py`, `test_domain_neutrality_acceptance.py`, `test_graphonly_field.py`, `test_domain_pack_shape.py`: 148 passed, 8 skipped (dormant packs) |
| Materially different reasoning, exercised on real Neo4j | `test_a3_real_graph_decision_gate_and_multi_hop_reach_are_exercised` passes. Reach crosses three `DEPENDS_ON` hops (4/6). `executable_now` does not admit the decision-blocked C1. `strategic_unblock` ranks C1 with readiness unknown. |

## Inventory edits at `657a64b` (asked: was any assertion weakened, was any digest re-pinned?)

| File | Observed | Verdict |
|---|---|---|
| `test_extension_capture.py` | `MAIN_DESIGN_PACKS_SHA256` (`c68af3a5…`) is unchanged and still computed over exactly main's three packs. `l9-org` is pinned separately in `ADMITTED_SINCE_SHA256` (`910b8764…a348`). Any other loadable pack makes the new equality fail. | Not weakened. No main digest re-pinned. |
| `test_legacy_pack_serving_boundary.py` | `"l9-org"` is added **to `SERVED_PACKS`** (now four packs). The file has no `ADMITTED_SINCE` constant. `SERVED_PACKS` feeds an exact set equality and a per-pack parametrized serving test, so the edit adds coverage. | Not weakened. It differs from the CTO's description ("new `ADMITTED_SINCE` constant; `SERVED_PACKS` stays main's three"); the CTO should note the actual shape. |
| `test_outcome_vocabulary_required.py` | `"l9-org": None` is added; the three main entries are unchanged. The module contract says a pack that does not write or read outcomes declares no label (the `cheese-aging` precedent). `l9-org` has `feedbackloop.enabled: false`. | Not weakened. It is the true value. |

Test run at `657a64b` plus the audit file: the three edited files, the lane tests and the neighbouring groups give 319 passed and 8 skipped (dormant packs). The 4 audit failures (A1 ×2, A2 ×2) are unchanged, and A3 passes.

## Observations (not findings; no test)

- The builder's own acceptance test for "materially different reasoning" asserts Cypher text from a capturing driver. The behaviour itself was shown only by `lanes/S1/replay_real_neo4j.py`, which is evidence and not a test. A3 now pins that behaviour as an integration test. It runs only where a Neo4j testcontainer is available.
- Spec documents edited outside `lanes/S1/` (ACCEPTANCE-MATRIX, CENSUS, DECISION-WORLD-MODEL-OWNERSHIP, DEPENDENCY-ORDER, SUCCESSOR-CAMPAIGN, M2B-CLOSE): EVIDENCE.md attributes them to the brief's amendment list. The auditor has not seen that brief, so whether they are in scope is **UNKNOWN**. They are not counted as findings. The one with consequences, FIRST-PROOF §7, is A2.

## Byte identity

The audit test file and this note are exactly the bytes of the auditor's own commit on `agent/s1/l9-org-pack`. The verdict line in the auditor's transcript names that commit.
