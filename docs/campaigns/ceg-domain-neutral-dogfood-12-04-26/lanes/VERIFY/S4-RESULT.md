<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, flywheel, result]
owner: engine-team
status: active
/L9_META -->

# S4 result: flywheel measurement and independent S3 replay

**Verdict (FIRST-PROOF §7 claim rule): no demonstrated leverage.**

- Arm iii (direct + CEG) is **0.121 below** arm i on correctness, and **0.115 below** arm ii.
- Its cost is about the same as either: tokens 1.01× arm i and 0.95× arm ii.
- Under the claim rule this stops Track C and Track E for the L9 domain until a new hypothesis is
  admitted. That is a valid result (FIRST-PROOF §7).

| Comparison | Arms | Result |
|---|---|---|
| Claim rule | iii vs i **and** iii vs ii | **no demonstrated leverage** |
| Replacement | iii vs ii | **no demonstrated advantage.** CEG does not replace Meta/Topology investigation: it is worse on correctness at about the same cost. |
| Incremental | iv vs ii | **no demonstrated advantage.** Adding CEG to Meta/Topology did not help: correctness is 0.050 lower (inside the ±0.05 "equal" band), and tokens are 1.02×, not ≤ 0.70×. |

Neither comparison changes the claim-rule verdict ([QUESTIONS.md](QUESTIONS.md) §4).

## What this rests on

**Spec, from `origin/main` at `290e58ab8cb497b5d36e097207420ec85aa2e89c`:**

- FIRST-PROOF §4 and §7;
- SUCCESSOR-CAMPAIGN §S4;
- [PREREG.md](PREREG.md), [QUESTIONS.md](QUESTIONS.md) and [REPLAY.md](REPLAY.md): unchanged since their merge in `9e3473f`;
- `lanes/S3/RESULT.md`, `REPRODUCTION.json` and `AUDIT.md`.

The pre-registration was not edited. Its deviations in execution are listed under
**Deviations** below, not amended into it.

**Repository SHAs used by every arm and by the replays:**

| Repository | SHA |
|---|---|
| CEG | `0c0a3d927df4ab923aa66e8f5cc8d70324838778` for the arms (predates S1–S3 and VERIFY); `290e58a` for the replays |
| Gate | `1b599afb19e82d973463f85f999cd690e258bc79` |
| EIE | `856901f889ea3e006e34aaee8539e0cf7445976d` |
| Topology | `1adca2d47572b4876c02a0d1c4efe5c7fce7848c` |
| Meta | `540e13f7d80969551b76a0e9120658d9cd09864e` |

These are the SHAs S2c compiled.

## 1. Independent replay (REPLAY.md)

### 1.1 S2: compile, extract, lower, materialize, read back

| Step (REPLAY §2) | Verifier result |
|---|---|
| 2.1 Recompile | From pristine checkouts at the five SHAs, with node v22.23.5, npm 10.9.9 and uv 0.13.8, using the S2 `compile.sh` command record. The packet `semantic_hash` is `sha256:b8162bac02d373477ee405d1fb535ba1559d46a9f52c1763a758407bf2c2e8d9`, **equal** to the receipt. Topology `SHA256SUMS` (23 files): **byte-identical**. Repository-model-bundle `SHA256SUMS`: **byte-identical**. Wall time 1 min 48 s. |
| Extract | `extract.py` on the recompiled packet. `repository-records`, `edge-records`, `contains-summary` and `MANIFEST.jsonl` are **byte-identical** to `lanes/S2/extract/`. |
| 2.2 Re-lower | `lower.py` on the verifier's extract gives 12 batches, **equal** to the committed `batches.jsonl`. Every batch matches its manifest digest (the form is `sha256(canonical JSON of the payload)`), and the row counts match. |
| 2.2 Independent accounting | The packet has 123 non-CONTAINS edges. 27 EXPOSES edges are lowered as compiled capabilities, each `evidence_ref` resolving to one packet edge id. The other 96 are exactly the manifest's `not_lowered` counts (59 + 2 + 4 + 8 + 2 + 2 + 8 + 11). 27 + 96 = 123. Compiled node rows are 32 (5 repositories, 27 capabilities) and curated node rows are 21 (9 capabilities, 5 findings, 4 interventions, 2 decisions, 1 objective). No row is mislabelled. |
| 2.3–2.4 Materialize and read back | A fresh database on the verifier's own `neo4j@sha256:745cfda6…87b5f37`, then `init_schema`, node `sync` and relationship `sync`. Read-back by content: 53 nodes (Capability 36, Decision 2, Finding 5, Intervention 4, Objective 1, Repository 5) and 56 edges (ADVANCES 4, BLOCKS 2, CONCERNS 6, OWNED_BY 4, PROVIDES 36, REQUIRES_DECISION 2, RESOLVES 2). These equal the manifest counts. **Every batch row is present verbatim in a stored entity, and every edge row on its exact source and target endpoints (0 missing).** A negative check confirms one reversed edge is reported missing. The overall read-back digest, with each edge's endpoints included, is `sha256:451821dc…68c36753`. The excluded bookkeeping keys are `_evidence_schema`, `_object_ref`, `_subject_ref` and `_tenant`. |
| 2.5 Idempotence | Replaying every edge batch leaves 56 edges with an **identical** edge digest, endpoints included. |
| Insertion order | A permuted, reversed-row insertion order (seed 7) gives an identical read-back digest. |

The manifest's own per-entity `content` digests were not recomputed in their form. The
verifier's check is independent: row containment, counts and its own per-label and per-type
digests.

### 1.2 S3: evaluation from the recorded inputs

| Check (REPLAY §3) | Result |
|---|---|
| Recorded inputs | `snapshot_manifest_sha256`, `snapshot_batches_sha256` and `pack_spec_sha256` **match** the files. |
| Flags | The four AG-04R flags on, every other setting at its default. |
| Coordinates | `get_domain` `served_revision` is `cf83c837…e482`, `0.1.0-proposed`, stage `proposed`, **equal** to the record. Effective weights recomputed from the pack (0.5 / 0.25 / 0.25), not from `weights_used`, which is `{}` (GAP-4). |
| `executable_now` | Digest `sha256:823d9bdf…2449`: **MATCH** |
| `strategic_unblock` | Digest `sha256:575ec8bf…c4d3`: **MATCH** |
| Determinism | The permuted insertion order gives the same two digests. |
| Hand score from the pack expressions and the read-back (§3.4) | No capability `DEPENDS_ON` or `DELIVERS` edge exists. Reach = 1 − 1/(1 + 0.5·n): C1 n = 1 (RESOLVES M2-L9, which BLOCKS one capability) gives 1/3; C2 likewise gives 1/3; C0 and C3 have n = 0, giving 0. Readiness is null for all four: none is declared. Effort is known only for C0: declared 0, so efficiency 1.0. Score = Σ weight × known dimension: C0 0.25, C1 0.1667, C2 0.1667, C3 0. The gate excludes C1 (DQ-3 `decided: false`) and C3 (DN-D1 `decided: false`) in `executable_now`. **This equals the engine output.** |
| Witness variants W1–W7 rebuilt by the verifier | **Run after audit finding V2** ([`S4/replay_witnesses.py`](S4/replay_witnesses.py); results are the `w*` lines of [`S4/replay.jsonl`](S4/replay.jsonl)). Each variant is rebuilt by the verifier from the base batches plus the delta the S3 fixture (`s3-witnesses/witness.py`) defines, on a fresh database. Per variant, the rebuild's payload digest equals the fixture's, and the S3 fixture run through the same engine gives the same evaluation digests: **digest MATCH for every variant W1–W7, 0 mismatches** (`fixture` field of each `w*` line). W4 and W5 carry no payload delta, and their digests equal the base. A delta-free control equals the base, and the base digests MATCH the record. |

**Witnesses (PREREG §2.2), the verifier's own rebuild:**

| Witness | Result |
|---|---|
| W1 (DQ-3 decided) | (a) holds: C1 becomes eligible and its gate failure disappears. **(b) NOT MET:** C1's readiness stays unknown (F-S4-1, D9). (c) holds: C3 stays excluded. (d) holds: C0 and C2 are identical except rank, in the same relative order. (e) holds: `strategic_unblock` is identical. |
| W2 (an irrelevant Repository revision) | Holds: identical in both directions. |
| W3 (controlled: 3 `DEPENDS_ON` edges onto `ceg:relationship-evidence-withdrawal`) | Holds. C1's reach goes from 0.333 to 0.667 and C0/C1 reverse in `strategic_unblock`. Other candidates, knownness and own scalars are unchanged, and `executable_now` is identical. There is no reversal in the base. |
| W4 (base) | Holds. C0's effort is a known 0 (efficiency 1.0) and not listed as missing. C3's effort is unknown, listed in `missing_evidence`, and contributes nothing. |
| W5 (beside the commercial `action-proof` tenant) | Holds. Commercial rows are identical with and without l9-org, l9-org rows are identical to the base, and no row carries the other tenant. |
| W6 (insertion order) | **Holds only for orders that sync Objective before Intervention (F-S4-6).** With the S3 permutation (rows reversed in every batch, edge batches reversed, nodes first) and the seed-7 permutation, results are identical. With batch order reversed too (Intervention before Objective), **every match row is lost in both directions (0 candidates)**, while every sync reports success. |
| W7 (controlled: no `RESOLVES` or `DELIVERS`) | Holds. C0 is first in both directions, and no candidate with unknown utility outranks it. |

**Replay verdict: MATCH** for the recorded base evaluation, so no CTO-BLOCKER on S3's reproduction
record. The witness rebuild adds the W6 order dependence (F-S4-6). Evidence:
[`S4/replay_s3.py`](S4/replay_s3.py) and [`S4/replay.jsonl`](S4/replay.jsonl) (one line per replay run: base, and seed 7).

### 1.3 S3 against the pre-registered base consequences (PREREG §2.1)

| Id | Result |
|---|---|
| B1 | **Partly met.** C1 is excluded in `executable_now`, but the failed gate is named `required_decisions_decided`, not DQ-3 (S3 E2). |
| B2 | **Partly met.** Same as B1 for C3 and DN-D1. S4 is not modelled. |
| B3 | Met. |
| B4 | Met. |
| B5 | Met. C3's readiness and effort are unknown and listed in `missing_evidence`, never 0. Its reach of 0.0 is a known value computed over the edges present: the snapshot models no C3 `RESOLVES` or `DELIVERS` edge (see F-S4-3). |
| B6 | **Not met as written.** Every `evidence_refs` is `[]` (S3 E1). Provenance exists only as `record_ref` and `source_class` on nodes and in the manifest. No row cites an evidence ref absent from the manifest, but that holds only because none is cited. |
| B7 | Met. S3 RESULT.md makes no strategic value claim. |

## 2. Arms (FIRST-PROOF §7; QUESTIONS.md §1)

**Run design.** Four arms × three runs, fresh subagents on this session's model, launched one run per arm per round so machine load was shared. Every run had the same question sheet (sha256 `29510828…0419`, no key), the same 45-tool-call budget and read access to the five repositories at the SHAs above. The sheet, the exact prompt of each arm (identical across its three runs) and the arm tool wrappers are in [`S4/arms.jsonl`](S4/arms.jsonl).

| Arm | Tools beyond repository read and search |
|---|---|
| i | none |
| ii | `arm-topology`: `impact`, `query-claims` and `inspect-packet` on the verifier's recompiled packet `b8162bac…` |
| iii | `arm-ceg-match` (source in `S4/arms.jsonl`): `match` in both directions over the verifier's own snapshot, plus read access to the pack spec |
| iv | ii + iii |

**Isolation** was instruction-level inside one container, not a sandbox. The CEG checkout holding VERIFY, S1–S3 and the answer key, and the verifier's replay output, were moved out of `/home/user` while the arms ran. Every run reported its sources (`SOURCES` in [`S4/runs.jsonl`](S4/runs.jsonl)); none reported a path outside its allowance.

**Meter.** The harness counters `subagent_tokens`, `tool_uses` and `duration_ms` were used for every
run ([`S4/ledger.jsonl`](S4/ledger.jsonl)).

**Scoring.** Scoring follows [QUESTIONS.md](QUESTIONS.md) §3 against the 54-item key: precision is 0
when no claim is countable, F1 is 0 when precision + recall = 0, and the macro mean is taken over
Q1–Q15. Scores are in [`S4/scores.jsonl`](S4/scores.jsonl); the computation is in
[`S4/score.py`](S4/score.py).

**Blind scoring (QUESTIONS §3; CTO directive V1).** [`S4/blind.py`](S4/blind.py) `relabel`, with the fixed seed `ceg-dn-dogfood-s4-v1-blind`, mapped the 12 answers to opaque ids B01–B12. It also stripped the citations and SOURCES that name an arm's tools, and sealed the map in [`S4/blind.jsonl`](S4/blind.jsonl), committed before any blind score (`47d5720d`). The relabelled set was scored with the unchanged `score.py` and key. `scores.jsonl` holds those blind rows, and `blind.py unblind` maps them back to arms. **The blind scores equal the earlier arm-keyed scores item for item on all 12 runs** (matched and unsupported vectors identical; arm-keyed version at `dfc58bff`). Every metric below and the §7 verdict are therefore unchanged, and the blind result governs.

### 2.1 Results (median over 3 runs; [min, max])

| Arm | Correctness | Unsupported claims | Order agreement | Tokens | Tool calls | Wall time (s) |
|---|---|---|---|---|---|---|
| i. Direct | **0.970** [0.934, 0.979] | 1 | 0.667 | 219 762 [216 719, 226 972] | 31 [23, 32] | 172.9 [150.5, 188.5] |
| ii. + Meta/Topology | **0.964** [0.926, 0.970] | 2 | 0.667 | 232 860 [220 254, 238 610] | 29 [25, 36] | 220.9 [177.0, 259.7] |
| iii. + CEG | **0.849** [0.845, 0.880] | 1 | 0.500 | 221 942 [217 657, 226 417] | 35 [32, 37] | 189.0 [160.7, 204.4] |
| iv. + Meta/Topology + CEG | **0.914** [0.886, 0.922] | 1 | 0.500 | 238 403 [234 708, 242 783] | 33 [33, 36] | 225.8 [206.1, 273.4] |

**Per category, median correctness:**

| Arm | Dependency Q1–3 | Impact Q4–6 | Blocking Q7–9 | Gaps Q10–12 | Comparison Q13–15 |
|---|---|---|---|---|---|
| i | 1.000 | 1.000 | 1.000 | 0.933 | 0.896 |
| ii | 1.000 | 1.000 | 1.000 | 0.889 | 0.933 |
| iii | 0.952 | 0.857 | 1.000 | 0.822 | 0.722 |
| iv | 1.000 | 0.917 | 1.000 | 0.933 | 0.722 |

**Verdict arithmetic** (PREREG §4 thresholds; the min–max correctness ranges overlap by less than
0.10 in every comparison, so none is inconclusive):

- **iii vs i:** Δ correctness −0.121, so it does not beat i. It is not equal either (|Δ| > 0.05), so
  the cost branch does not apply. Result: no advantage.
- **iii vs ii:** Δ −0.115, tokens 0.953×. Result: no advantage.
- **iv vs ii:** Δ −0.050, which is equal within ±0.05, and unsupported claims 1 ≤ 2. The cost branch
  needs tokens ≤ 0.70×; observed 1.024×. Result: no advantage.

### 2.2 Why the CEG-bearing arms scored lower

This is evidence from the runs, not a claim about CEG in general.

1. **Q13: the decision is not named** (S3 E2). All six runs with `arm-ceg-match` answered from the `executable_now` view: "excluded by the failed gate `required_decisions_decided`" for C1 and C3, without DQ-3 or DN-D1. They matched 1 of 3 key items; the arms without CEG read the decisions from the records and matched 2–3.
2. **Q14: unmodelled reach was read as evidence** (F-S4-3). Every CEG-bearing run ordered `{C1 = C2} > {C0 = C3}` by `downstream_reach`, placing C3 below C1 and C2 only because the snapshot gives C3 no `RESOLVES` or `DELIVERS` edge, while the records make C3's value conditional on S4. It also tied C1 with C2 (baseline C1 ≻ C2). Order agreement: 0.500 for every CEG-bearing run, 0.667–0.833 without CEG.
3. **Q4 and Q12: anchoring.** CEG-bearing runs more often answered from the graph's single reach edge and its `missing_evidence` rows, and listed fewer of the evolution exit rows (M5-P05, M6-P05) and owner plans the key holds.
4. **No cost reduction.** Every arm spent 216k–243k tokens. The questions mostly need source facts the snapshot does not carry (contracts, handlers, evolution exit rows), so the match views did not shorten the investigation.

## 3. One-off build cost (S1 + S2), amortization

| Item | Value |
|---|---|
| Wall time | **144.6 min**, from campaign admission (PR #667 merged 19:30:14Z) to the S2 merge (PR #671 merged 21:54:48Z). S1 (#670) and S2c (#669) ran concurrently. |
| Pull requests | #669 S2c (+996 lines), #670 S1 (+986 / −20), #671 S2 (+725) |
| Tokens and tool calls of S1 and S2 | **UNKNOWN.** No lane recorded them: `lanes/S1/EVIDENCE.md`, `lanes/S2/*` and `lanes/S3/*` carry no cost record. |
| Verifier machine cost to reproduce S2 | Recompile 1 min 48 s, plus materialization in seconds. This excludes authoring. |
| Break-even k\* | **Undefined against arm i**: arm iii has no marginal saving (tokens 1.01×, wall time 1.09×). **Against arm ii, k\* ≈ 272 uses** on wall time (8 676 s of build over a saving of 31.9 s per Q-sized use); tokens cannot be amortized while the build tokens are unknown. Both comparisons are moot: arm iii is less correct. |

## 4. Findings carried

| Id | Finding |
|---|---|
| F-S4-1 | **W1(b) is NOT MET** (S3 E3, AUDIT G1), accepted under operator exception **D9 = A**. No committed record gives C1 a readiness value, so C1's readiness stays unknown however DQ-3 is set. The pre-registered requirement is unchanged and still open. |
| F-S4-2 | **C0 ranks first in both directions only because it is the only candidate with a known effort** (declared 0, efficiency 1.0). C1–C3 have unknown readiness and effort. Unknown dimensions contribute nothing, so their utility is **unknown, not lower or negative**. **The S3 order is not an intervention-utility result.** The verifier's hand score confirms the mechanism: C0's 0.25 is 0.25 × 1.0 from effort alone. |
| F-S4-3 | **Reach in the snapshot reflects modelled edges, not dependency truth.** The snapshot holds no capability `DEPENDS_ON` edge and no `DELIVERS` edge. C3 has no `RESOLVES` edge, so its reach is a *known* 0.0. In S4 that known zero drew agents into an unsupported "C3 < C1, C2" ordering. Under Option A semantics this is a modelling limit of the S2 lowering, not an engine defect. It is consistent with PREREG B5 as written, but B5 did not anticipate that a known-zero reach would be read as an order. |
| F-S4-4 | **E2 cost correctness in S4.** Gate diagnostics name the gate (`required_decisions_decided`), not the decision node, so the graph answer to "which failed gate excludes C1 or C3" is less specific than the records. |
| F-S4-5 | **E1:** every `evidence_refs` is `[]`. Graph rows carry no evidence ref for an agent to follow, which weakens B6 and the provenance mechanism (ACCEPTANCE-MATRIX row 10). |
| F-S4-6 | **The snapshot depends on node-batch order, and the sync reports success anyway.** <ul><li>The interventions endpoint writes its `ADVANCES` taxonomy edge with `OPTIONAL MATCH` on the Objective, so a missing target writes no edge (`engine/sync/generator.py:546-551`).</li><li>Interventions synced before objectives get no `ADVANCES` edge. The `advances_objective` gate then admits no candidate, and `match` returns 0 rows in both directions.</li><li>Every sync batch still returns `success`.</li><li>S3's W6 holds only because its permutation kept Objective before Intervention.</li><li>Pre-registered W6 says "different insertion order" without restriction, so **W6 is not met in general.**</li><li>Lowering and materializing the snapshot need a stated batch order: objectives before interventions. A future continuous sync (Track C) would need deferred or ordered taxonomy edges.</li><li>Classification: a silent-ordering hazard in generic sync, `generic-repair` candidate. Not repaired in this docs-only lane.</li></ul> |
| GAP-4 limitation (RESULT §6) | `query_id` is minted per call and `scoring_meta.weights_used` is `{}`. The replay reproduced S3 only through the caller-side record (served revision, recomputed weights). It is not provable from the response alone. A spec swap between calls is undetectable; the verifier checked `served_revision` around the run. |
| M2-L9 limitation (RESULT §6) | Relationship evidence cannot be withdrawn within a snapshot. A revision needs a new snapshot in a fresh database (`engine/sync/generator.py:1409-1426`). |
| Snapshot, not world model | Option A applies: no currentness, completeness or retirement claim. 96 of 123 compiled edges are not lowered. |

## 5. Deviations from the pre-registration in execution

The pre-registration is not amended. These are reported as found.

1. **Blind scoring: resolved.** The first scoring saw arm identity (auditor V1). Per CTO directive V1, the answers were relabelled under a committed seed and sealed map, re-scored blind, then unblinded (§2). The blind scores are identical to the arm-keyed ones, so no metric or verdict changes. `scores.jsonl` is the blind-keyed record.
2. **Witness variants: resolved.** They were first not rebuilt (REPLAY §3.3; auditor V2). Per CTO directive V2, each of W1–W7 is rebuilt from the S3 fixture definitions and replayed. Every variant has a payload and evaluation digest MATCH against the S3 fixture, with 0 mismatches (§1.2). The rebuild also found F-S4-6, under a stronger permutation than S3's.
3. **The arm-tool surface was chosen by the verifier.** FIRST-PROOF names "`l9-topology impact / claims`" and "the S3 `match` views"; the wrappers expose exactly `impact`, `query-claims`, `inspect-packet` and `match` with any query. Arm iii could also read the pack spec.
4. **Isolation was instruction-level** (§2).
5. **Edits after the runs.** For the Ruff gate, `replay_s3.py` was split into helpers and `score.py` / `tools/arm_ceg_match.py` use `sys.stdout.write` and context-managed files. After review, the edge read-back also records each edge's endpoints, so a miswired relationship is caught. The tools read `L9_VERIFY_NEO4J_*` from the environment (ENV-001; the secret scan rejected the throwaway local password the arms ran with, which is not committed). The committed [`replay.jsonl`](S4/replay.jsonl) is a re-run with all of these: both S3 digests MATCH, 0 rows missing, idempotent. The arms ran the pre-edit bytes of `arm_ceg_match.py`.

## 6. Verifier cost of this S4

About 75 tool calls by the verifier session. The twelve arm runs cost 2 737 087 tokens, 382 tool
calls and 2 429 s of summed run time. Verifier tokens are UNKNOWN: the session exposes no meter to itself.

**Full suite NOT RUN** (docs-only lane). No engine, test, fixture or S1–S3 file is changed.
