<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4r, prereg]
owner: engine-team
status: active
/L9_META -->

# VERIFY: S4-R pre-registration (a re-measurement after generic repairs)

**Status: ADMITTED (operator decision D18 = A, 2026-12-05 UTC).** This document is a new hypothesis. Under FIRST-PROOF §7, no demonstrated leverage stops Track C and Track E for the L9 domain "until a new hypothesis is admitted". It authorizes nothing until the operator admits it. Admission is recorded by amending this line, in a separate commit, with the operator's decision id: D18 = A. Nothing else in this document changed on admission.

**Verifier.** The independent verifier named by operator decision D2. It authors no repair in this campaign. It writes the measurement only.

**Isolation statement.** Committed before any repaired output exists:
- None of the repairs in §2 has landed or been run.
- The verifier has seen the S4 outputs (`S4-RESULT.md`, `S4/`) and nothing produced by a repaired engine.
- Everything below is fixed from records on `main` at the commit that adds this file.

## 1. What S4 found, and what this hypothesis is about

S4 recorded **no demonstrated leverage**.

**Medians** (`S4-RESULT.md` §2.1):

| Arm | Correctness | Tokens |
|---|---|---|
| i. Direct | 0.970 | 220k |
| ii. + Meta/Topology | 0.964 | 233k |
| iii. + CEG | 0.849 | 222k |
| iv. + Meta/Topology + CEG | 0.914 | 238k |

**Causes diagnosed** (§2.2, §4):

| Id | Cause |
|---|---|
| **C-a** (F-S4-4) | Gate diagnostics name the gate (`required_decisions_decided`), not the decision node. All six CEG-bearing runs matched 1 of 3 Q13 key items. |
| **C-b** (F-S4-3, F-S4-2) | A reach the snapshot does not model is reported as a *known* 0.0. Every CEG-bearing run then ordered C3 below C1 and C2 at Q14, and order agreement fell to 0.500. C0 leads only through its one known effort. |
| **C-c** (F-S4-5) | Every `evidence_refs` is `[]`, so a graph row gives the agent nothing to follow back to the records (Q4, Q12 anchoring). |
| **C-d** (GAP-4) | The response carries no evaluation coordinates. That does not by itself explain the correctness loss, but it bounds what a consumer can trust. |
| **C-e** (F-S4-6) | A batch-order hazard in sync. Fixed by #679. |
| **W1(b)** | NOT MET (D9 = A). C1 has no recorded readiness. |

**Hypothesis H-R.** Once the generic repairs in §2 have landed, arm iii stops losing on the questions where S4 attributed its loss to C-a, C-b and C-c. It reaches at least equal correctness with arms i and ii, and FIRST-PROOF §7's claim rule decides whether that is leverage.

**Falsifiable.** H-R is refuted if, at the repaired revision, the §7 claim rule (§4 below) still records no demonstrated leverage.

**The verifier's prior is that refutation is the most likely outcome.** S4 spent 216k–243k tokens in every arm, because Q mostly needs source facts the snapshot does not carry. Equal correctness without a 30 % token cut is no leverage.

## 2. Repairs this hypothesis depends on (entry condition)

Each repair must be generic. It is specified by an outcome on the S2 snapshot and must work for any domain pack. None of them may be keyed to Q. The verifier authors none. Each lands on CEG `main` through its own admitted lane, with its own tests.

| Id | Addresses | Acceptance outcome the verifier checks before any arm runs |
|---|---|---|
| R1 | C-a | In `executable_now` on the re-materialized S2 snapshot, the row for every candidate excluded by `required_decisions_decided` names each undecided decision node behind it: DQ-3 for C1, DN-D1 for C3. |
| R2 | C-b | A downstream-reach value is reported as **known** only when the snapshot carries the dependency facts that determine it. On the S2 snapshot, C3's reach is not a known 0.0 unless a lowered record states that C3 unlocks nothing. Any lowering change this needs must be re-lowered, re-replayed and re-receipted as S2 was. |
| R3 | C-c | Every scored `match` row carries a non-empty `evidence_refs` that resolves to a lowered record, for each dimension with a known value. |
| R4 | C-d | With `match_evaluation_coordinates_enabled` on for the S4-R run, the evaluation is reproducible from the response alone. The response carries `evaluation.served_revision`, `evaluation.spec_digest`, and the weights actually applied in a non-empty `scoring_meta.weights_used`. Its `evaluation.evaluation_id` is deterministic: a second identical request returns the same id and the same rows. GAP-4 landed this way as #684 (`2e5eb53`). |
| — | C-e | #679 on `main`. Already met. |

**R4 alignment (CTO answer on #683).** The first draft asked for an echoed request id. #684 keeps the per-call `query_id` and adds a deterministic `evaluation_id` instead, computed over tenant, spec digest and normalized request. R4's purpose is reproducibility from the response alone, so the acceptance outcome now tests that property against the mechanism that landed. It no longer names one field. The flag is default-off, so the S4-R run records it as set.

**Not a repair.** W1(b) depends on a campaign record giving C1 a readiness value. It is not an engine repair, and S4-R does not wait for it. It stays NOT MET, and that is reported, unless such a record lands before the run.

**Entry condition.** All of the following hold. Otherwise S4-R does not run (§5).
- R1–R4 are merged.
- The S2 snapshot has been re-lowered and re-materialized at the repaired CEG revision, and replayed by the verifier as in REPLAY.md, with a digest recorded per view.
- Each repair's acceptance outcome above has been checked and recorded.

## 3. Arms, questions and scoring: unchanged from S4, except the role of Q10

**Arms.** i–iv are as in QUESTIONS.md §1. The prompts are the exact prompt texts in `S4/arms.jsonl`.
- Arms iii and iv reach the `match` views through the same wrapper, pointed at the repaired engine and the re-materialized snapshot. That target is the only change.
- Every arm keeps the same model (recorded by id), the same 45-tool-call budget and fresh contexts.

**Questions and key.** QUESTIONS.md Q1–Q15 and its key, unchanged.
- **Why unchanged.** The key states facts at the S4 evidence SHAs. Changing Q would make S4 and S4-R incomparable.
- **Read access.** To keep the key valid, every arm reads the repositories at the same SHAs as S4 (`S4-RESULT.md`, "Repository SHAs used by every arm"). Only the CEG engine behind the `match` views moves to the repaired revision.

**Contamination control.** The key has been public on `main` since `9e3473f`. Before any arm runs, the verifier checks every repair's diff and records the result. If a diff contains a QUESTIONS.md question id, key-item text, or a value present only in the key, that repair is excluded and S4-R does not run (§5).

**Q10: excluded from the primary verdict.**

*The verifier's judgment on #684:*
- Its diff contains no QUESTIONS.md question id and no key-item text.
- Its gap statement ("`weights_used` echoes the request weights") paraphrases AG-04 `GAPS.md` GAP-4 and FIRST-PROOF §6. Those records predate the key, and the key itself cites them.
- So #684 is **not contaminated**: it was not derived from the key.

*Why Q10 is excluded anyway.* Q10 is confounded.
- Q10 asks which reproduction fields are "missing today". Its key states the answer at the S4 SHAs: the request id, the served version and digest, and the effective weights.
- Arms i and ii see only that state.
- Arms iii and iv also call the repaired engine. With R4 on, its responses carry exactly those coordinates. A CEG-bearing arm can therefore describe the repaired system correctly, and still be scored against a key that records the gap.
- The difference in Q10 scores would measure which system an arm was shown, not how well it investigated.

Re-keying Q10 would not fix this. Arms i and ii read only the S4 SHAs, so no single key is true for every arm.

*How Q10 is handled:*
- The **primary verdict**, meaning the claim rule, replacement and incremental comparisons and every threshold in §4, is computed on the macro F1 over the 14 questions Q1–Q9 and Q11–Q15, for every arm.
- Q10 is still asked, in its place, so the prompts stay unchanged. It is scored blind, and reported per arm with the 15-question correctness, as a secondary figure that never changes the verdict.
- The S4 comparison is reported on both bases. S4's 14-question medians are recomputed from `S4/scores.jsonl`, so S4 and S4-R are compared on the same 14 questions.

**Scoring.** QUESTIONS.md §3, applied blind.
- A new relabel seed, `ceg-dn-dogfood-s4r-v1-blind`, is committed with the sealed map before any scoring, as in S4.
- `S4/score.py` is used unchanged.
- The same consistent scoring rules recorded in S4 apply. They are listed in `S4-RESULT.md` §2.

**Runs.** Exactly 3 per arm, fixed now.

## 4. Claim rule, bands and what counts as leverage: unchanged (computed on 14 questions)

**Thresholds.** These come from PREREG.md §4, verbatim in effect:
- **Equal:** correctness within 0.05, and unsupported claims not higher.
- **Beats:** correctness at least 0.10 higher, unsupported claims not higher, and no cost greater beyond the 5 % tolerance.
- **Cost-reduction branch:** marginal tokens ≤ 0.70 ×, and tool calls and wall time not greater, both with the 5 % tolerance.

**Comparisons and verdicts.** These come from QUESTIONS.md §4:
- **Claim rule:** iii vs i **and** iii vs ii.
- **Replacement:** iii vs ii.
- **Incremental:** iv vs ii.
- Verdicts are computed on the medians of the 14-question correctness (§3, Q10).
- A comparison whose min–max correctness ranges overlap by more than 0.10 is **inconclusive**.

**Leverage counts only if** arm iii beats both i and ii under those rules. Anything else, including equal correctness without the cost cut, is **no demonstrated leverage**.

**Amortization** is reported, and it bounds the claim's scope (PREREG §4).
- The one-off cost is the S1+S2 build plus the R2 re-lowering and re-materialization.
- This time the verifier records tokens and tool calls for the re-lowering it runs. The S1+S2 build tokens remain UNKNOWN, as S4 found.
- If k\* > 20, a positive verdict is recorded as "leverage demonstrated marginally; not amortized within 20 uses".

**Mechanism checks.** These are reported, and they never change the verdict.
- **M1.** Arm iii's median Q13 F1 is at least arm i's (C-a).
- **M2.** Arm iii's median order agreement is ≥ 0.667, and no CEG-bearing run orders C3 below C1 or C2 by reach alone (C-b).
- **M3.** Arm iii's median Q4 and Q12 F1 are each at least arm iii's S4 values (C-c).

If the verdict is leverage and M1–M3 fail, it is reported as "leverage not attributable to the repairs". If M1–M3 hold and the verdict is no leverage, it is reported as "repairs removed the measured losses; no cost advantage".

## 5. Stop rule

S4-R stops, with no arm run, and the reason is recorded, if any of these holds:
- the entry condition (§2) is not met;
- a repair fails its acceptance outcome;
- the re-materialized snapshot's replay fails;
- a repair diff fails the contamination check.

Once started:
- the 3 runs per arm are not extended;
- a run is excluded only for a recorded harness fault, such as a tool error, a timeout before any answer, or a wrong prompt. It is re-run once, and the exclusion and re-run are reported;
- an inconclusive comparison is recorded as inconclusive. No runs are added to resolve it.

**This is the last measurement on Q.** If S4-R records no demonstrated leverage, Track C and Track E stay stopped for the L9 domain. No further re-measurement on Q1–Q15 is admissible. Q has then been used twice, and a third pass on it would fit the questions rather than test CEG. A further attempt needs a newly admitted hypothesis with a new question set and a key written before any arm runs.

## 6. Outputs

All outputs are written by the verifier under `lanes/VERIFY/S4R/`, plus `lanes/VERIFY/S4R-RESULT.md`:
- the repair acceptance record (§2);
- the contamination check (§3);
- the replay of the re-materialized snapshot;
- the arms' raw answers, the cost ledger and the blind scores;
- the claim-rule, replacement and incremental verdicts;
- M1–M3, amortization, and any deviations from this document.
