<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, close-record, m2b, record-hygiene]
owner: engine-team
status: active
/L9_META -->

# Close record — "CEG-M2B-EVIDENCE-INTEGRITY" lanes folded into this campaign

**Decision.** Operator decision D3 (2026-12-04): fold the never-formalized
"CEG-M2B-EVIDENCE-INTEGRITY" lanes into CEG-DOMAIN-NEUTRAL-DOGFOOD as closed lanes, with one
close record cited from [CENSUS.md](CENSUS.md) §A. The closed M2 campaign folder
(`../ceg-m2-adaptive-graph-intelligence-12-03-26/`) is **not edited**; its `M2-CLOSE` rows that
still call these lanes open (CLOSE.md:91-93) are superseded by citation here, not rewritten.

**What this record is.** A record-hygiene close. It asserts only what the merged pull requests
and their lane evidence show. It re-runs nothing, re-asserts no closed campaign's tests, and
activates no flag.

## Lanes

| Lane | Pull request | Merge commit (`main`) | Merged (UTC) | Scope delivered | Lane evidence |
|---|---|---|---|---|---|
| **M2-L5B** — conflict carrier v1, CEG side (M2-P04 gap 2) | #664 "M2-L5B: conflict carrier v1, CEG side (flags default off)" | `576b2df6922c8de96a3c843b6349dbbf7e81d998` | 2026-12-04T05:24:37Z | `sync_conflict_marker_enabled`, `match_consumer_conflicting_evidence_enabled`, `_attach_conflicting_evidence` in `handle_match`; both flags default off | `../ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L5B/EVIDENCE.md` |
| **M2-L8** — GDS tenant isolation, evidence-state filtering, edgeless `communitymatch` delta | #665 "feat(gds,scoring): GDS tenant isolation, evidence-state filtering and P-12 singleton fix behind default-off flags (M2-L8)" | `7e7911e76e139d6c35d4d5e15c6190502327a753` | 2026-12-04T05:50:28Z | `gds_tenant_scoped_projection_enabled`, `gds_projection_evidence_filter_enabled`, `communitymatch_singleton_as_unknown_enabled`; all default off | `../ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L8/EVIDENCE.md` |

Merge facts were read from the GitHub REST pulls endpoint on 2026-12-04. Flag names are quoted
from the lane evidence (M2-L5B/EVIDENCE.md:42; M2-L8/EVIDENCE.md:42, :81-91, :183).

## Disposition

| Item | Disposition | Next step | Owner |
|---|---|---|---|
| M2-L5B, CEG side | **closed** (merged) | Rail hand-off as recorded in M2-L5B/EVIDENCE.md:148-175; activation is an operator decision (OD-6) | operator (flags); joint rail with EIE |
| M2-L8 Louvain tenant isolation | **closed** (merged) | Activation is an operator decision (OD-6) | operator |
| M2-L8 edgeless `communitymatch` delta | **closed** (measured; fixed behind `communitymatch_singleton_as_unknown_enabled`) | Pack policy activation decision | pack owner / operator |
| M2-L8 leftovers: nodeSimilarity tenant crossing; production GDS version unknown; singleton knownness (M2-L8/EVIDENCE.md:208-223) | **open**, not closed by this record | Own lanes; not on this campaign's path | CEG engine team |
| M2-L9 / DQ-3 relationship-evidence withdrawal | **open**, not part of the M2B lanes | See [CENSUS.md](CENSUS.md) §A and §D | CEG and EIE jointly |

## What this record does not claim

- No production activation of any of the flags above.
- No re-verification of the lanes' tests in this campaign.
- No change to the M2 campaign's own records; the stale rows are listed in [CENSUS.md](CENSUS.md) §A.
