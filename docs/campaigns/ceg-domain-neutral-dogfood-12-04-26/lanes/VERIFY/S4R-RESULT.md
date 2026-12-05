<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4r, result]
owner: engine-team
status: active
/L9_META -->

# VERIFY: S4-R result (re-measurement after the generic repairs)

**Verdict (FIRST-PROOF §7 claim rule, applied to [S4R-PREREG.md](S4R-PREREG.md) §4): no demonstrated leverage. H-R is refuted.**

The repairs worked as intended. Arm iii no longer loses on the questions S4 traced to C-a, C-b and C-c, and mechanism checks M1–M3 all hold. Arm iii now **equals** arm i: median correctness is the same, and unsupported claims are not higher. It does not cut cost: tokens are 0.98× arm i's, not ≤ 0.70×. Against arm ii it is 0.057 lower, just outside the equal band.

Under S4R-PREREG §4 this reads **"repairs removed the measured losses; no cost advantage."**

By S4R-PREREG §5, this is the last measurement on Q. Track C and Track E stay stopped for the L9 domain. A further attempt needs a newly admitted hypothesis with a new question set and a key written before any arm runs.

| Comparison | Arms | Result |
|---|---|---|
| Claim rule | iii vs i | **No demonstrated advantage.** Correctness equal: Δ 0.000; unsupported 0 vs 0. The cost branch fails: tokens 0.98×, not ≤ 0.70×. Tool calls 0.97× and wall time 1.04× are within tolerance. |
| Claim rule | iii vs ii | **No demonstrated advantage.** Δ −0.057, outside the ±0.05 equal band and short of the +0.10 needed to beat. Tokens 0.99×. |
| Replacement | iii vs ii | **No demonstrated advantage** (same as the row above). |
| Incremental | iv vs ii | **No demonstrated advantage.** Correctness equal: Δ −0.044; unsupported 0 vs 0. Tokens 1.01×, not ≤ 0.70×. |

No comparison is inconclusive: in each one, the min–max correctness ranges overlap by at most 0.045, under the 0.10 limit.

## 1. Inputs and procedure

Everything below is computed by [`S4R/result.py`](S4R/result.py), and its output is [`S4R/result.jsonl`](S4R/result.jsonl). It re-scores nothing.

| Input | Record |
|---|---|
| Entry condition | R1–R4 merged, and each acceptance outcome met on the re-materialized S2R snapshot ([`S4R/replay.jsonl`](S4R/replay.jsonl), `protocol.jsonl` `entry_repairs`). The replay was idempotent, and two evaluations gave identical digests. |
| Contamination | 6 repairs clean. #684 matches one 6-word phrase from FIRST-PROOF §6; the CTO ruled it clean on evidence (`contamination.jsonl`, `protocol.jsonl` `cto_decision_contamination_684`). |
| Run flags | The S4 flags plus R1 (`match_gate_blocking_nodes_enabled`), R3 (`match_edge_evidence_refs_enabled`, `match_dimension_evidence_edges_enabled`) and R4 (`match_evaluation_coordinates_enabled`). R2 is pack-level: tenant `l9-org-r` at the pinned spec path. Every other flag kept its default. Recorded before the first run. |
| Runs | 12 = 4 arms × 3, one run per arm per round, fresh subagents. Every arm got the exact S4 prompt bytes; the sha256 of every transmitted prompt was verified. Model `claude-opus-5-5`. 45-call budget. Read access at the S4 SHAs. No exclusions. Answers: [`S4R/runs.jsonl`](S4R/runs.jsonl), each byte-identical to the run's hand-back. Costs: [`S4R/ledger.jsonl`](S4R/ledger.jsonl), the harness meter. |
| Blind scoring | Relabelled with seed `ceg-dn-dogfood-s4r-v1-blind` under the CTO's mask rule (§5). `blind.jsonl` was committed at `10ce9dc7` before any score. The builder scored it with the frozen `S4/score.py` and the S4 citation rule, merged as #701 at `921f9ed9` (AUDIT PASS). |
| Unblinding | [`S4R/sealed_map.jsonl`](S4R/sealed_map.jsonl) has sha256 `e2ed05b6…0a66`, **equal** to the digest committed in `blind.jsonl` (`blind.py unblind` and `result.py` both check it). |

## 2. Results (median over 3 runs; [min, max]; primary correctness over 14 questions)

| Arm | Correctness (14 q) | Unsupported (14 q) | Q10 F1 | Correctness (15 q) | Order agreement | Tokens | Tool calls | Wall time (s) |
|---|---|---|---|---|---|---|---|---|
| i. Direct | **0.927** [0.912, 0.992] | 0 | 1.00 | 0.932 | 0.833 [0.500, 0.833] | 231 879 [228 128, 238 039] | 33 [31, 35] | 174.3 [167.3, 185.5] |
| ii. + Meta/Topology | **0.984** [0.968, 0.984] | 0 | 1.00 | 0.985 | 0.833 | 229 114 [226 867, 240 126] | 35 [27, 36] | 234.2 [187.1, 376.6] |
| iii. + CEG | **0.927** [0.906, 0.956] | 0 | 1.00 | 0.932 | 0.833 | 227 208 [223 549, 227 220] | 32 [31, 35] | 180.5 [171.3, 198.1] |
| iv. + Meta/Topology + CEG | **0.940** [0.938, 0.951] | 0 | 1.00 | 0.944 | 0.833 | 232 299 [228 452, 233 866] | 34 [30, 36] | 194.7 [193.0, 204.3] |

Per run (`blind id`, 14-question correctness):

| Arm | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| i | B12 0.992 | B07 0.912 | B02 0.927 |
| ii | B03 0.968 | B10 0.984 | B08 0.984 |
| iii | B04 0.927 | B11 0.906 | B09 0.956 |
| iv | B06 0.938 | B05 0.940 | B01 0.951 |

Per category, median correctness. This is for reporting only; the verdicts use Q1–Q9 and Q11–Q15 as a whole.

| Arm | Dependency Q1–3 | Impact Q4–6 | Blocking Q7–9 | Gaps Q10–12 | Comparison Q13–15 |
|---|---|---|---|---|---|
| i | 1.000 | 0.857 | 1.000 | 1.000 | 0.852 |
| ii | 1.000 | 1.000 | 1.000 | 1.000 | 0.963 |
| iii | 0.963 | 0.857 | 1.000 | 0.889 | 0.963 |
| iv | 1.000 | 0.857 | 1.000 | 0.889 | 0.963 |

**Q10** was scored and is reported (S4R-PREREG §3). It never changes the verdict. Every run scored F1 1.0 on it, so the 15-question and 14-question figures order the arms the same way.

**Against S4, on the same 14 questions** ([`S4R/baseline14.jsonl`](S4R/baseline14.jsonl)):

| Arm | S4 median | S4-R median | Change |
|---|---|---|---|
| i | 0.968 | 0.927 | −0.041 |
| ii | 0.962 | 0.984 | +0.022 |
| iii | 0.838 | 0.927 | **+0.089** |
| iv | 0.908 | 0.940 | +0.032 |

Arm iii's gap to the best non-CEG arm shrank:

| Comparison | S4 gap | S4-R gap |
|---|---|---|
| iii vs i | −0.130 | 0.000 |
| iii vs ii | −0.124 | −0.057 |

Arm i fell 0.041 between the two measurements with nothing changed on its side. Its range is wide: B07 scored 0.912, with order agreement 0.500. That is the run-to-run variance three runs per arm allows.

## 3. Verdict arithmetic

The thresholds are PREREG §4 as fixed in S4R-PREREG §4, applied to the medians. "Not greater" allows the 5 % tolerance on tool calls and wall time. Equal-correctness branch: tokens ≤ 0.70×, and tool calls and wall time not greater.

- **iii vs i.** Δ correctness 0.000, so equal. Unsupported 0 ≤ 0. Cost ratios: tokens 0.980×, tool calls 0.970×, wall time 1.035×. Tokens are not ≤ 0.70×, so the cost-reduction branch fails. Range overlap 0.045 ≤ 0.10. **No demonstrated advantage.**
- **iii vs ii.** Δ −0.057, outside the equal band and below +0.10. Cost ratios: tokens 0.992×, tool calls 0.914×, wall time 0.771×. Range overlap −0.012, so the ranges are disjoint. **No demonstrated advantage.**
- **iv vs ii.** Δ −0.044, so equal. Unsupported 0 ≤ 0. Tokens 1.014×, not ≤ 0.70×. Range overlap −0.017. **No demonstrated advantage.**
- **Claim rule.** Arm iii beats neither i nor ii, so the result is **no demonstrated leverage**.

## 4. Mechanism checks (reported; they never change the verdict)

| Check | Pre-registered test | Observed | Holds |
|---|---|---|---|
| M1 (C-a) | Arm iii's median Q13 F1 ≥ arm i's | 1.000 vs 1.000. Every CEG-bearing answer names DQ-3 for C1 and DN-D1 for C3. In S4, every one matched 1 of 3. | **Yes** |
| M2 (C-b) | Arm iii's median order agreement ≥ 0.667, and no CEG-bearing run orders C3 below C1 or C2 by reach alone | 0.833. All six CEG-bearing runs call C3's reach unknown or insufficient evidence. iv-1 and iv-2 also list the weighted-score order with C3 at 0.0, and each states that this 0.0 is unknown, not a known zero. | **Yes** |
| M3 (C-c) | Arm iii's median Q4 and Q12 F1 ≥ arm iii's S4 values | Q4 0.571 vs 0.571; Q12 0.667 vs 0.667 | **Yes** (equal, not improved) |

With M1–M3 holding and the verdict negative, S4R-PREREG §4 reports this as **"repairs removed the measured losses; no cost advantage."** M3 holds only at equality: the evidence refs did not lift Q4 or Q12 above S4.

## 5. Scoring and blinding notes

**The citation rule, sensitivity** (AUDIT; [`S4R/SCORING-NOTES.md`](S4R/SCORING-NOTES.md)). The committed scores use the S4 reading: a citation whose only defect is its line number does not make a claim unsupported. The literal reading changes five answers. The table gives 15-question correctness as the notes state it.

| Blind id | Run | Lenient | Strict | Unsupported, strict |
|---|---|---|---|---|
| B02 | i-3 | 0.932 | 0.893 | 4 |
| B04 | iii-1 | 0.932 | 0.805 | 7 |
| B07 | i-2 | 0.918 | 0.776 | 8 |
| B08 | ii-3 | 0.985 | 0.908 | 9 |
| B10 | ii-2 | 0.985 | 0.867 | 6 |

Strict medians (15 q): i 0.893, ii 0.908, iii 0.912, iv 0.944.

Under the strict reading, arm iii is about equal to arms i and ii on correctness, but strict unsupported counts rise in i, ii and iii. Its tokens are still 0.98–0.99× theirs, so the claim-rule verdict is the same under either reading: no demonstrated leverage.

**Blinding.** Under the CTO's mask rule (`protocol.jsonl` `cto_decision_mask_rule`, ~04:44Z), every response token absent from all five S4-SHA checkouts and not in the key was masked before relabel. The derivation is in [`S4R/mask_derivation.py`](S4R/mask_derivation.py), with its output in [`S4R/mask_derivation.jsonl`](S4R/mask_derivation.jsonl): 50 tokens, all masked. It also covered the capability ids, edge types and spec path found by the verifier's own sweep. Match scores and ranks (0.25, 0.1667) were left unmasked, following the S4 precedent; the scoring notes record that some answers quote them. Two answers (B04 and B11, both Q10) mention "the arm tool". Q10 is outside the primary verdict.

**S4 blinding exposure** (AUDIT, recorded as the CTO directed; S4 evidence is not edited). S4's blinding masked citation tags but not the response field names and values only the CEG-bearing arms could produce. S4's blind scorer could therefore have told CEG-bearing answers apart. This bears on how S4's frozen verdict is read, not on the verdict itself. S4's blind scores equalled its arm-keyed scores item for item, and its verdict was negative.

## 6. Amortization (reported; it bounds the claim's scope)

| Item | Value |
|---|---|
| One-off build | S1+S2: 144.6 min wall; tokens UNKNOWN (S4-RESULT §3). The R2 re-lowering, re-replay and re-receipt landed in #688 and #691; their lane recorded no tokens or tool calls. The verifier's re-materialization and replay (`replay_s2r.py`) were not metered either. |
| Break-even k\* | **Undefined against arm i.** Arm iii saves 2 % of tokens per use but costs 3.5 % more wall time, and the build tokens are unknown. **Against arm ii,** arm iii saves 53.7 s of wall time per Q-sized use, so k\* ≥ 162 uses (8 676 s of S1+S2 build ÷ 53.7 s, with R2 excluded). That is above 20. The comparison is moot either way: arm iii is less correct than arm ii, and there is no leverage verdict to qualify. |

## 7. Findings carried

| Id | Finding |
|---|---|
| F-S4-1 | **W1(b) is NOT MET**, accepted under operator exception **D9 = A**. No committed record gives C1 a readiness value. The requirement is unchanged and still open; AUDIT's xfail tests keep it visible. |
| F-S4R-1 | **The repairs fixed what they targeted, without a cost effect.** C-a: the blocking nodes are now named. C-b: unmodelled reach is now unknown. C-c: rows now carry evidence refs. Arm iii's correctness rose by 0.089, but every arm still spent 223k–240k tokens. The questions mostly need source facts the snapshot does not carry, as S4 found. |
| F-S4R-2 | **Q14 C1 ≻ C2 is missed by every run of every arm.** Every answer calls C1 and C2 tied or incomparable, so order agreement is capped at 0.833. This is not a CEG effect. |
| F-S4R-3 | **The secret scanner flagged public digests.** GitGuardian flagged a public spec digest and two evaluation ids in an intermediate commit of #695 (`b3efe722`). The file was fixed at `f95cfe3f`; resolving the incidents is the security owner's decision. |

## 8. Deviations from the pre-registration

| Deviation | Decision |
|---|---|
| Seal committed as a digest, not the map | S4R-PREREG §3 says the seed "is committed with the sealed map before any scoring, as in S4". S4 committed the map itself, inside `S4/blind.jsonl`, so its scorer could read arm identity (audit B1 on #689). On the CTO answer on #689, S4-R committed the seed and the map's sha256 (`e2ed05b6…0a66`) in `blind.jsonl` at `10ce9dc7` before any score, and kept `sealed_map.jsonl` uncommitted. It revealed the map only after the score commit (#701, `921f9ed9`); the revealed map's sha256 equals the committed digest. The map was fixed before scoring, as the pre-registration requires, but it was committed as a digest. |
| Tenant `l9-org-r` instead of the prompts' "(tenant l9-org)" | `engine/config/loader.py:289` binds a tenant to `spec.domain.id`. Prompt bytes unchanged. CTO decision (a′). |
| #684 contamination | One 6-word overlap with key Q5(d). CTO ruled it clean on evidence. |
| Mask extended during the runs (B3, B4, CTO mask rule, verifier sweep) | Applied to every arm alike before relabel. `blind.jsonl` was committed once, at `10ce9dc7`. The rule-derived re-relabel was byte-identical to it. |
| Re-lowering cost not metered | S4R-PREREG §4 asks the verifier to record tokens and tool calls for the re-lowering it runs. The re-lowering ran in the R2 lane, and the verifier's re-materialization was not metered. This affects amortization only, which is moot under a negative verdict. Reported to the CTO. |
| Wall time of ii-1 (376.6 s) | The run handed back while one of its own background calls was still running. The answer was kept as delivered, and it was not a harness fault. It is arm ii's maximum and does not move its median. |
