<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, evidence, s3]
owner: engine-team
status: active
/L9_META -->

# S3 result: graph-derived evaluation of C0–C3 on the frozen S2 snapshot

Lane S3 of [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) §S3, against [FIRST-PROOF.md](../../FIRST-PROOF.md) §§2–6. This is a **graph-derived evaluation**: evidence, not a strategic value rating (FIRST-PROOF §3). It is not compared with the verifier's baseline, which is S4's job.

**Status: accepted under operator exception D9 (2026-12-04), not fully conformant.** W1(b) is **NOT MET**. The pre-registered requirement (FIRST-PROOF §5 W1, PREREG §2.2 W1(b)) stands unchanged. It was not amended after results existed. The cause is that no committed campaign record gives C1 a readiness value, so C1's readiness stays unknown however DQ-3 is set. Readiness is never invented. W1(b) stays open, and S4 carries the gap as a finding. Every other witness and sub-consequence is met as stated below.

**Mechanism.** The S2 snapshot (`s2-snapshot/batches.jsonl`, unchanged) is materialized through the D8 boot path and native `sync` on `neo4j:5.18-enterprise` (image `sha256:745cfda6713a7fa14f763d0730f464fd5b16afaccf5328ff9b4c5785c87b5f37`). It is then evaluated with `match` only, request `{objective_id: OBJ-1, top_n: 10}`, in both directions. The four AG-04R flags are on in the test process only; production defaults are unchanged. The `engine/` diff is empty.

## Evaluation

| Direction | Order (score) | Excluded (failed gate) | Ties | Pareto front |
|---|---|---|---|---|
| `executable_now` | **C0** 0.25 > **C2** 0.1667 | C1, C3 (`required_decisions_decided`) | none | C0, C2 |
| `strategic_unblock` | **C0** 0.25 > **C1** 0.1667 = **C2** 0.1667 > **C3** 0.0 | none | C1 = C2 on every dimension; order by engine tie-break | C0, C1, C2 |

Per row (the same in both directions wherever a row is eligible):

| Row | Reach | Readiness | Effort efficiency | Weighted contributions | Missing evidence |
|---|---|---|---|---|---|
| C0 (no intervention) | 0.0 known | unknown | 1.0 known (declared effort 0) | reach 0.0, effort 0.25 | readiness |
| C1 (M2-L9 / DQ-3) | 1/3 known (resolves M2-L9 → blocks 1 capability) | unknown | unknown | reach 0.1667 | readiness, effort |
| C2 (GAP-4) | 1/3 known (resolves GAP-4 → blocks 1 capability) | unknown | unknown | reach 0.1667 | readiness, effort |
| C3 (Track C) | 0.0 known (no resolves or delivers edge) | unknown | unknown | reach 0.0 | readiness, effort |

**Insufficient evidence.** No candidate has a declared readiness, and C1–C3 have no declared effort. Every candidate's score therefore rests on reach, plus C0's declared zero effort.
- **C0 ranks first in both directions because it is the only intervention with known effort.** That is **not** evidence that C1–C3 have negative or lower utility. Their utility is **unknown, not negative**: the unknown dimensions contribute nothing to the score instead of being scored as low.
- C1 versus C2 is a tie that the snapshot cannot break.

**Exclusion diagnostics.** C1's `executable_now` row names the gate `required_decisions_decided`. C1 REQUIRES_DECISION DQ-3, which is undecided. C3's row names the same gate; C3 requires DN-D1, which is also undecided. The diagnostic names the gate, not the decision node (finding E2).

**Evidence refs.** Every `evidence_refs` field is `[]` (finding E1). Row provenance is the candidate's `record_ref` and `source_class` plus the S2 manifest. Compiled facts are bound to packet `b8162bac…e8d9`, and curated facts to their campaign records.

## Witnesses (FIRST-PROOF §5; consequences from lanes/VERIFY/PREREG.md §2.2)

Real-Neo4j tests are in `tests/integration/test_l9_org_s3_evaluation.py`, and unit counterparts are in `tests/unit/test_l9_org_s3_witnesses.py`. Each variant is the snapshot with one named change, built in memory by [`witness.py`](../../../../../tests/fixtures/design_packs/l9-org/s3-witnesses/witness.py). The unit tests prove each change is exactly that change.

| Witness | Variant | Result |
|---|---|---|
| W1 relevant evidence | DQ-3 `decided: true` (controlled; DQ-3 is contested, LOWER-RECEIPT L5; PR #666's D19 claim is not used as evidence) | (a) **holds**: C1 becomes eligible in `executable_now` and its gate failure disappears. (b) **not met** (NOT MET, accepted under operator exception D9, open; the pre-registered requirement is unchanged): C1's readiness stays unknown, because no committed campaign record gives C1 a readiness value, and readiness is null when it is absent whatever the decision. (c) **holds**: C3 stays excluded on DN-D1. (d) **holds**: C0 and C2 rows are identical except their ranks, and their relative order is the same. (e) **holds**: `strategic_unblock` is unchanged. The change is attributable to DQ-3 alone. |
| W2 irrelevant evidence | `Repository Quantum-L9/l9-meta-injector` revision changed | **Holds**: both directions are identical. The unit test shows no gate, traversal step, scoring expression or match entity names `Repository`, and no Repository edge type appears in them. |
| W3 controlled ranking | **Controlled**: 3 `DEPENDS_ON` edges onto `ceg:relationship-evidence-withdrawal`, the capability C1 unblocks | **Holds**: C1's reach rises from 1/3 to 2/3 and the pair C0/C1 reverses in `strategic_unblock` (C1 0.333 > C0 0.25). The other relative orders, every own-scalar dimension and all knownness are identical. `executable_now` is identical, since C1 is excluded there. The reversal does not occur in the base run. This is not evidence about the real snapshot. |
| W4 known zero vs unknown | base | **Holds**: C0's declared effort 0 is a known effort contribution and is not listed as missing. C3's effort is unknown, listed in `missing_evidence`, and absent from its contributions, never reported as 0. |
| W5 tenant isolation | l9-org beside the commercial `action-proof` tenant | **Holds**: the commercial rows are identical with and without l9-org present, and the l9-org rows are identical with and without the commercial tenant. No row carries the other tenant. |
| W6 determinism | the same facts with reversed insertion order (rows and edge batches) | **Holds**: identical rows and order in both directions. |
| W7 abstention | **Controlled**: no `resolves` or `delivers` edges, so no candidate has positive known utility | **Holds**: C0 is first in both directions. No candidate with unknown utility outranks C0. |

## Reproduction (caller-side record)

[`REPRODUCTION.json`](REPRODUCTION.json) holds:
- the requests and flags;
- the snapshot manifest, batches and pack digests;
- `served_revision` from `admin get_domain` (pack `cf83c837…e482`, `0.1.0-proposed`);
- the effective weights (`w_reach` 0.5, `w_readiness` 0.25, `w_effort` 0.25, which are the pack defaults, since the requests override none and the response echoes `weights_used: {}`) and the Neo4j image digest;
- the result digest per direction, computed as sha256 of canonical JSON without `query_id` and `execution_time_ms`:
  - `executable_now`: `sha256:823d9bdf…2449`
  - `strategic_unblock`: `sha256:575ec8bf…c4d3`

`test_base_evaluation_matches_the_reproduction_record` reproduces both digests.

```bash
uv run pytest -m unit tests/unit/test_l9_org_s3_witnesses.py          # 7 passed
uv run pytest tests/integration/test_l9_org_s3_evaluation.py           # 8 passed (local real Neo4j, image above)
```

Integration tests run in the nightly deep plan, not on pull requests, so the real-Neo4j run above was local.

## Findings

- **E1: evidence refs are empty.** The engine fills `evidence_refs` only from a pack `feature_catalog` entry's `evidence_ref_property` (`engine/handlers.py:853-861`, `:893-903`). The merged S1 pack declares no feature catalog, so no row carries an evidence ref, even with `match_consumer_evidence_refs_enabled`. This is a pack-modelling gap, not an engine defect.
- **E2: exclusion diagnostics name the gate, not the decision.** `failed_gates` gives `required_decisions_decided` for both C1 and C3, not DQ-3 or DN-D1. Telling them apart requires reading the graph or the W1 variant.
- **E3: W1(b) is NOT MET on this snapshot** (see W1). The cause is missing readiness evidence (no committed C1 readiness record), not the gate. It is accepted under operator decision D9 as an open exception: the requirement is not changed, S3 is not claimed fully conformant, and S4 carries the gap as a finding.

## Limitations (FIRST-PROOF §6)

- **GAP-4:** `engine/handlers.py:1984` mints a fresh `query_id`, and `scoring_meta.weights_used` is `{}` (request overrides only). The result is reproducible through the caller-side record above, not from the response alone.
- **M2-L9:** relationship evidence cannot be withdrawn within a snapshot. W1 changes a node fact, not a relationship.
- **Snapshot, not world model (Option A):** no claim of currentness, completeness or retirement. 96 of 123 compiled edges are not lowered (LOWER-RECEIPT L3, L4).
- **Curated facts** (candidates, findings, decisions) come from campaign records and are marked `curated`. DQ-3's state is contested (LOWER-RECEIPT L5).
