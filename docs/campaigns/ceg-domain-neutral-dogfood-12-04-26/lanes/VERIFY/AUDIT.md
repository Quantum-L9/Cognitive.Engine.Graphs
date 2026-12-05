<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, audit]
owner: engine-team
status: active
/L9_META -->

# VERIFY S4 — independent audit of conformance to the pre-registration (PR #674)

**Subject:** PR #674, head `1188efb9e06c83d65b9eebbfc44379028f066a93`.
**Scope:** whether the S4 execution conforms to [PREREG.md](PREREG.md), [QUESTIONS.md](QUESTIONS.md) and [REPLAY.md](REPLAY.md). The auditor does **not** re-score the arms; scoring and the verdict are the verifier's.
**Findings as tests:** the `test_v*` functions in `tests/unit/test_l9_org_pack_audit.py`, owned by the auditor.

## Conforms

| Check | Evidence |
|---|---|
| PREREG, QUESTIONS and REPLAY unedited | Each is byte-identical to `origin/main` at `290e58a` |
| Scope | Every changed file is under `lanes/VERIFY/`. The C-18 header fixes (`1188efb`) touch only `S4` files. No other file changes. |
| S3 replay recorded | `S4/replay.jsonl`: base and a seed-7 permutation. Both S3 digests (`823d9bdf…`, `575ec8bf…`) equal the recorded ones. |
| Arms i–iv | 4 arms × 3 runs, one meter (`S4/ledger.jsonl`). The medians in S4-RESULT §2.1 follow from the committed data: `score.py` on `scores.jsonl` gives iii 0.8492 and iv 0.9144, and the ledger gives tokens i 219 762, ii 232 860, iii 221 942, iv 238 403. The verdict arithmetic uses the PREREG §4 thresholds. |
| Replacement and incremental | Reported apart from the §7 verdict (iii vs ii; iv vs ii), as QUESTIONS §4 requires |
| Findings carried | W1(b) NOT MET (F-S4-1); the C0 known-effort caveat (F-S4-2); GAP-4 and M2-L9 limitations; E1 and E2 |
| Build cost | S1+S2 wall time 144.6 min, amortized (k\* ≈ 272 against arm ii on wall time; undefined against arm i). Build tokens are stated as UNKNOWN. |

## Non-conformances (disclosed by the verifier in S4-RESULT §5; pinned as failing tests)

| # | Requirement | Observed | Test |
|---|---|---|---|
| V1 | QUESTIONS §3: score blind to arm identity, relabelling answers with random ids | Scored with arm identity visible. The verifier raised whether to have an independent blind re-score. | `test_v1_scores_were_produced_blind_to_arm_identity` |
| V2 | REPLAY §3 step 3: re-run each witness variant W1–W7, rebuilt by the verifier | Only the base and one insertion-order permutation (counted as W6) | `test_v2_replay_reruns_every_witness_variant` |

The disclosure is honest. Accepting either deviation, or requiring the step to be redone, is the CTO's or the operator's decision. These tests record the gap; they do not rule on it.
