<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, lane-s3, audit]
owner: engine-team
status: active
/L9_META -->

# Lane S3 — independent audit (PR #672)

**Subject:** PR #672, heads `29a5252`, `d5ce64b` and the combined head that carries this note.
**Spec:** [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) §S3, [FIRST-PROOF.md](../../FIRST-PROOF.md) §§2–6, VERIFY PREREG §2.2 and REPLAY.md:35.
**Findings as tests:** the `test_g*` functions in `tests/unit/test_l9_org_pack_audit.py`, owned by the auditor.
**Governing projection:** `l9.projection/coding-agent-execution@1`, `ADMITTED_AND_CURRENT`, bundle `@acbd296b0714`.

## Findings

| # | Finding | Status |
|---|---|---|
| G1 | **W1(b) is NOT MET.** With DQ-3 decided, C1 passes the `executable_now` gate (W1(a) holds). Its readiness stays unknown, because no committed campaign record states C1's readiness. The S3 exit requires every witness to meet its pre-registered consequence, so the S3 exit is not met. The lane's own W1 test asserted the opposite of W1(b). | **Open; accepted by operator decision D9 = A** (2026-12-04 17:55 ET): merge with W1(b) recorded NOT MET. `test_g1_w1b_meets_its_pre_registered_consequence` and `test_g1_real_graph_w1_makes_c1_readiness_known` are strict expected failures. Their reason names the condition, the unchanged requirement (FIRST-PROOF §5 W1(b)) and the removal trigger. The auditor checked that each turns red (`XPASS(strict)`) once W1(b) holds. Every other witness, and W1(a), (c), (d) and (e), still assert. |
| G2 | The reproduction record lacked the effective weights (FIRST-PROOF §6, GAP-4) and the Neo4j image digest (REPLAY.md:35). | **Fixed at `d5ce64b`.** The weights equal the pack `defaultweight`s (0.5 / 0.25 / 0.25), and the request overrides none. The digest `sha256:745cfda6…87b5f37` equals the `RepoDigests` of the `neo4j:5.18-enterprise` image the auditor ran. |

`test_g1_result_records_w1b_not_met_and_claims_no_complete_conformance` pins three facts in RESULT.md:
- W1(b) is stated as NOT MET;
- no complete S3 conformance is claimed;
- C0 leads because it alone has a known effort, which is not evidence that C1–C3 have negative utility.

## Checks that passed (auditor's own run)

- All 15 lane tests pass on real Neo4j, and both `result_sha256` digests reproduce.
- Only W3 changes a ranking, and only in its marked controlled variant. W2, W5 and W6 require identical results, W1(d) requires the same relative order, and W7 is also controlled.
- W1 runs on an in-memory variant, and the pinned S2 snapshot files are not touched by the PR.
- The four AG-04R flags are set by `monkeypatch` in tests only.
- RESULT.md makes no comparison with the verifier's baseline.
- The `engine/` and `chassis/` diff is empty.
