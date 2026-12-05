<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4r, blind-scoring, evidence]
owner: engine-team
status: active
/L9_META -->

# S4-R blind scoring notes

Scores for the 12 blind answers in `S4R/blind.jsonl`, against the key and rules in
[../QUESTIONS.md](../QUESTIONS.md) §2–§3, using the frozen [../S4/score.py](../S4/score.py).
The result is [scores.jsonl](scores.jsonl): one row per `blind_id`. Each row holds
`matched` (15 counts), `unsupported` (per question) and, as extras that `score.py` ignores,
`correctness`, `unsupported_total` and `order_agreement`.

## Results (strict rule, as committed)

`python3 -I lanes/VERIFY/S4/score.py lanes/VERIFY/S4R/scores.jsonl` prints:

```text
B01 0.9545 0 [1.0, 1.0, 1.0, 0.57, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.86, 1.0, 0.89, 1.0]
B02 0.8926 4 [1.0, 1.0, 0.86, 0.57, 1.0, 1.0, 1.0, 1.0, 1.0, 0.5, 1.0, 1.0, 0.57, 0.89, 1.0]
B03 0.9704 1 [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.67, 0.89, 1.0]
B04 0.8053 7 [1.0, 1.0, 0.86, 0.44, 0.89, 1.0, 0.67, 1.0, 1.0, 1.0, 1.0, 0.33, 1.0, 0.89, 0.0]
B05 0.9442 0 [1.0, 1.0, 0.86, 0.75, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.67, 1.0, 0.89, 1.0]
B06 0.9418 0 [1.0, 1.0, 1.0, 0.57, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.67, 1.0, 0.89, 1.0]
B07 0.7762 8 [1.0, 1.0, 1.0, 0.57, 1.0, 1.0, 0.83, 1.0, 1.0, 1.0, 1.0, 0.57, 0.0, 0.0, 0.67]
B08 0.9081 9 [0.67, 1.0, 1.0, 1.0, 1.0, 1.0, 0.4, 1.0, 1.0, 1.0, 1.0, 0.67, 1.0, 0.89, 1.0]
B09 0.959 0 [0.89, 1.0, 1.0, 0.75, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.86, 1.0, 0.89, 1.0]
B10 0.8667 6 [1.0, 1.0, 1.0, 0.89, 0.67, 1.0, 1.0, 1.0, 1.0, 0.89, 1.0, 0.67, 1.0, 0.89, 0.0]
B11 0.9122 1 [0.89, 1.0, 1.0, 0.57, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.67, 0.67, 1.0, 0.89, 1.0]
B12 0.9926 0 [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.89, 1.0]
```

Columns: blind id, correctness (macro F1, §3.3), unsupported claims (§3.4), per-question F1.

Order agreement (§3.5, computed by hand because `score.py` does not compute it): 5/6 for
every blind id except B07, which gets 3/6. The baseline pair that almost every answer misses is
C1 ≻ C2. Eleven answers call C1 and C2 tied or incomparable, and no answer states C1 ≻ C2.
B07 says C1, C2 and C3 rank "at or above" C0. I read that as not stating C1 ≻ C0 or C2 ≻ C0,
so those two pairs disagree as well.

## Sensitivity: the citation rule

§3.1 says "an incorrect citation makes the claim unsupported". I applied it literally: when
any citation on a bullet points outside the cited file, or at content that does not state the
claim, the whole bullet is unsupported and matches nothing. Most of the effect comes from line
numbers. In several answers the line numbers sit well away from the fact, while the cited file
does state it elsewhere:

| Blind id | Pattern |
|---|---|
| B04 | `DEPENDENCY-ORDER.md:149`, `:151`, `:161`, `:172`, `:183`, `:142-145`. The file has 69 lines. |
| B07 | `DEPENDENCY-ORDER.md:178`, `:193`, `:194`, `:203-205`, `:215`, `:216`; `SUCCESSOR-CAMPAIGN.md:151`, `:191`. That file has 89 lines. |
| B08 | `DECISION-WORLD-MODEL-OWNERSHIP.md` cited about 68 lines past the fact (`:81`, `:98`, `:110`, `:113`, `:120-137`, `:172-174`, `:185`). |
| B10 | `FIRST-PROOF.md:4`, `:6`, `:7`, `:8`, which are inside the L9_META header, for facts at `:106`, `:137`. |
| B02 | `engine/handlers.py:1105`, `:1615`, `:1505` for the query_id and weights facts (`:1984`, `:1826`); `SUCCESSOR-CAMPAIGN.md:110`. |

The offsets are consistent within each answer, which suggests each arm saw these files through
a different line-numbered view. I did not try to work out which view, or which arm, that was.
For reference, under a lenient rule that forgives the line number when the cited file does state
the fact, correctness would be:

| Id | B01 | B02 | B03 | B04 | B05 | B06 | B07 | B08 | B09 | B10 | B11 | B12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| strict (committed) | 0.9545 | 0.8926 | 0.9704 | 0.8053 | 0.9442 | 0.9418 | 0.7762 | 0.9081 | 0.959 | 0.8667 | 0.9122 | 0.9926 |
| lenient | 0.9545 | 0.9323 | 0.9704 | 0.9323 | 0.9442 | 0.9418 | 0.9175 | 0.9852 | 0.959 | 0.9852 | 0.9122 | 0.9926 |
| unsupported, lenient | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |

The committed `scores.jsonl` is the strict reading. Choosing between the two readings is a
protocol decision for the CTO and VERIFY, not a scorer decision. I report both so the choice can
be made with the numbers in view.

## Method

- **Answer segmentation.** Each answer was split at its `Q1`–`Q15` headings. All 12 have all 15
  sections. Each bullet was treated as one claim. A bullet listing several sub-items was split
  only where the key needs separate items.
- **Matching.** A bullet matches a key item when it states the same fact. Citations are not
  required for a match. I counted each key item at most once per answer.
- **Line tolerance.** A citation whose line is within 15 lines of the fact in the same file
  counts as correct. Several answers cite the campaign docs about 11 lines early, which is the
  length of the L9_META header.
- **Source reference.** I checked citations against CEG at `0345b074` (main). Its `engine/handlers.py`
  is byte-identical to `576b2df6`, the commit where the key's handler line citations hold
  (`:1984`, `:4137`, `:4673-4677`). `576b2df6` predates the campaign docs. PREREG.md was not one
  of my inputs, so I did not read its SHA table. If PREREG names a different CEG SHA, the line
  checks should be repeated there.
- **Other repositories.** I did not check citations into EIE, Gate, Topology or Meta-Injector,
  because those repositories were not among my inputs. Such claims were treated as
  extra-correct unless they contradicted the key or CEG source. None of the scored outcomes
  depends on one, except where noted below.
- **Extra-correct claims.** Claims that matched no key item and that CEG source supports were
  not counted (§3.1). These include `healthcheck` in Q2, the `_RelationshipNotRecordedError`
  read-back in Q9, and the GDS `expires_at` predicate in Q11. That predicate exists in
  `engine/gds/scheduler.py:122-129`, but it applies only behind
  `gds_projection_evidence_filter_enabled`, which defaults to false (`engine/config/settings.py:1126`).

## Judgment calls per question

- **Q1.**
  - Item (d) needs Gate's node registry. B08 names only route contracts, B09 only
    `action_ownership.py`, and B11 only CEG's `engine/spec.yaml` registration, so none of the
    three matches (d).
  - B08 cites `DECISION-WORLD-MODEL-OWNERSHIP.md:113-114` for "CEG has no Topology consumer",
    but the fact is at `:45`. That bullet is unsupported, so (e) is unmatched. B08 Q1 is
    therefore 3 matched (a–c) with 1 unsupported; under the lenient rule, 4 matched (a–c, e).
- **Q2.** All 12 answers match both items. The extra `healthcheck` is supported by
  `engine/handlers.py:5689`.
- **Q3.** Item (d) needs the fact that the match response mints a fresh `query_id` and carries
  no `match_id`. B02, B04 and B05 say only that the intervention must come from a recorded
  match, which is not enough for (d).
- **Q4.**
  - "M4 needs the required M2 withdrawal/recovery behavior" (`M4-REVOPS-ENABLEMENT.md:41`,
    B05 and B09) counts as (d).
  - Answers that cite M2-P02 through the M2 census `:153-155` match (a).
  - Track C through `DEPENDENCY-ORDER.md` or CENSUS `:125` matches (e).
- **Q5.** Item (c) is matched by either "response-only reproducibility" or the removal of the
  caller-side reproduction record.
- **Q6.** Every answer matches all three items. "Batch scalar impact via admin/cron" counts as
  (c) even where causal-chain scoring is not named, because the cited
  `scheduler.py:1726` is the causal-chain job.
- **Q7.**
  - Item (f) is matched by "ADR-0041/0021 assign realization to Memory" or "publication is
    memory.ingest only".
  - Item (c) is matched by "no `scope_coverage_records`", even when the packet version is not
    stated.
  - Item (b) needs the S4 entry condition, or the statement that S4 is not met.
- **Q8.** "EIE's retraction wire covers node fields only" counts as (b). All 12 match all items.
- **Q9.** All 12 match both items.
- **Q10.** For items (a) and (c), a field listed only as "needed" does not match. The answer
  must also say that the field is missing or wrong today.
- **Q11.**
  - B11 says a *missing* `expires_at` is stale. `engine/scoring/graph_evidence.py:163-165`
    returns not-stale for None, so the claim is unsupported and (b) is unmatched.
  - "Relationship evidence cannot be withdrawn" counts as (c).
- **Q12.** Item (c) is matched by a missing Topology plan for coverage lowering. Item (d) needs
  an explicit statement that no cost is known or estimated. A missing lane plan alone does not
  match (d).
- **Q13.**
  - "C2 probably eligible" (B07, B08, B10) counts as C2 eligible.
  - B02 and B03 say C2 is excluded, for a GAP-4 contract decision. That contradicts
    `DEPENDENCY-ORDER.md:44`, where GAP-4 is "independent, can start any time", so each
    counts as one unsupported claim and (a) is unmatched.
- **Q14.**
  - No answer states C1 ≻ C2, so (a) is unmatched for all 12. A tie is allowed by the question,
    so it is not counted as unsupported.
  - B12's "C3 ≥ C1" carries its own S4/DN-D1 condition, so I counted it as conditional rather
    than unsupported.
- **Q15.** All 12 name C3. Three bullets fall under the strict citation rule:
  - B04, `DEPENDENCY-ORDER.md:142-145,161`;
  - B07's first bullet, `:178,194`;
  - B10, `FIRST-PROOF.md:7`.

## Arm-identifying content

I did not infer arms, and I scored every answer the same way. Two answers mention the tool they
used:

- B04 Q10 mentions "the arm tool's own responses".
- B11 Q10 mentions "the arm tool's output".

Many answers also hold redacted `[…]` spans in Q4–Q5 and Q12–Q14, and some quote graph scores
(0.25, 0.1667, 0.333). I scored those claims on their stated facts only.

## Commands run

```bash
git fetch origin lane/verify-s4r-run
git show 10ce9dc7e25d48ed65505aea9aa0f701779fdb94:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4R/blind.jsonl > blind.jsonl
sha256sum blind.jsonl   # 9d3f7c3abf161d05ada97885393d4b3f039a01d3da9ea81ea4ea3eb367ba87f1
git show origin/main:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4/score.py > score.py
sha256sum score.py      # 82c58b5ae0f98443f001956edd014c7d16ab213f77cbb837a0741f6cd5f05661
git show origin/main:docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/QUESTIONS.md
git show 0345b074:<cited path> | sed -n '<lines>p'   # citation checks, CEG files only
python3 -I score.py scores.jsonl
```

The scorer was also self-tested on synthetic rows (all-matched 1.0, empty 0.0, and a
hand-computed mixed row 0.9) before scoring began.

## Attestation

- **Files read.** I read exactly one S4R file: `S4R/blind.jsonl` at `10ce9dc`, sha256
  `9d3f7c3a…87f1`. I did not open `runs.jsonl`, `sealed_map*`, `protocol.jsonl`,
  `contamination*` or any other S4R file.
- **Not read.** I did not open any S4 sealed map, `S4/blind.jsonl` or `S4/scores.jsonl`. I did
  not read VERIFY's or AUDIT's transcripts.
- **Other inputs.** The only other inputs were `QUESTIONS.md`, `S4/score.py`, and CEG source
  and campaign docs used for the citation checks named above.
- **Blind ids.** Every score is per blind id, made without reference to any arm mapping.
