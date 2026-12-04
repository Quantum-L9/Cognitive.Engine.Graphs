<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, acceptance-matrix, readiness]
owner: engine-team
status: active
/L9_META -->

# Acceptance matrix and readiness claims

## 1. Same generic mechanism, two materially different reference domains

The RevOps column cites existing M3 witnesses (`tests/integration/action_graph/`, AG-04
witnesses under `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/evidence/witnesses/`).
The L9 column names the witness the successor must produce
([FIRST-PROOF.md](FIRST-PROOF.md) §5).

| # | Generic mechanism | RevOps reference (existing) | L9 reference (required) | Structurally different? |
|---|---|---|---|---|
| 1 | Native admission of a domain pack | A01, A02 | S1 admission test (`tests/unit/test_l9_org_pack.py`) | Yes, by reasoning behavior: through the same `match` compilation the L9 pack performs candidate-anchored multi-hop dependency reach and gates on an organizational decision state, which `action-proof` does not. A disjoint vocabulary is supporting evidence only. |
| 2 | Hard gate exclusion, with reasons | A06, A07, GAP-3 | `executable_now` gate on an undecided cross-owner decision | Yes: the gate is on an organizational decision state, not commercial terms |
| 3 | **Multi-hop structural dependency reach** | not exercised (AG context is one hop) | Candidate-anchored `*1..N` reach over DEPENDS_ON / ENABLES / BLOCKS | **L9-only mechanism** |
| 4 | Related-fact consequence | A11 (ranking reverses) | W1: the justified consequence only. W3: ranking reversal only in a controlled variant | Yes: consequence-first, not ranking-first |
| 5 | Irrelevant-fact invariance | A08 (decoy context) | W2 | Comparable |
| 6 | Known zero vs unknown | A12 | W4 (unknown cost or readiness) | Comparable |
| 7 | Abstention | A14 | C0 no-intervention, W7 | Comparable |
| 8 | Deterministic evaluation | A16 | W6 | Comparable |
| 9 | Tenant isolation | A05; GDS #665 | W5 (L9 tenant beside a commercial tenant) | Comparable |
| 10 | **Evidence provenance by source class** | evidence refs (GAP-2 flags) | `compiled` (Topology packet hash) vs `curated` (campaign record) facts carried as edge evidence | **L9-only mechanism** |
| 11 | **Capability and evidence-gap discovery** | GAP-1 missing evidence on a prospect | Missing proof on capabilities and on intervention prerequisites; findings that block capabilities | **L9-only mechanism** |
| 12 | Explanation and contribution | A18 (four flags) | Same four flags on S3 rows | Comparable |
| 13 | Reproduction | A19 caller-side record | Same. GAP-4 limitation stated. | Comparable |
| 14 | Outcome against a baseline | not in M3 | S5 via `outcomes` with `match_id`, measured against C0 | **L9-only in this campaign** |
| 15 | Evidence withdrawal | M2 scalar withdrawal (#660) | Not applicable to a frozen snapshot. M2-L9 limitation stated. | — |

**Anti-renaming rule (reasoning behavior, operator direction 2026-12-04):** generic intelligence
is shown by materially different reasoning behavior on the same engine, never by different
labels. A renamed copy of the commercial ontology with the same reasoning shape does not count,
however disjoint its vocabulary; and legitimate domain semantics are not distorted to achieve
zero engine diff or artificially different labels. Concretely, at least three L9-only
mechanisms must pass. Rows 3, 10, 11 and 14 are candidates. If fewer than three pass, the L9
case does not count as evidence of generic intelligence, whatever rows 1–9 show.

## 2. Separate readiness claims (baseline `7e7911e`, before any successor lane)

### Generic engine

| Capability | Readiness | Evidence |
|---|---|---|
| Admission, gates, scoring, knownness | ready | [CENSUS.md](CENSUS.md) §B rows 1, 3 |
| Candidate-anchored relationship reasoning | ready by configuration | CENSUS.md §B row 2 |
| Subject-anchored impact and views | not ready (GR-1, GR-2) | CENSUS.md §B |
| Explanation and contribution | ready behind four default-off flags | AG-04R #653 |
| Evaluation coordinates | not ready (GAP-4) | CENSUS.md §A |
| Relationship withdrawal | not ready (M2-L9) | CENSUS.md §A |
| Continuous lifecycle (retirement, scope completeness, atomic multi-batch, restoration) | not ready | CENSUS.md §C |
| Pack-supplied inference | not ready (GR-5) | CENSUS.md §B |

### RevOps reference application

| Stage | Readiness | Evidence |
|---|---|---|
| Synthetic action evaluation | demonstrated (A01–A17, A19; A18 with flags) | M3 outcome |
| Gate leg, Odoo leg | not demonstrated (A20, A21) | M3:70-71 |
| Real declared workflow end to end | not demonstrated (M4 target) | docs/evolution/M4-REVOPS-ENABLEMENT.md |

### L9 reference application

| Stage | Readiness | Lane |
|---|---|---|
| Domain pack admitted | not started | S1 |
| Snapshot materialized | not started | S2 |
| Graph-derived evaluation | not started | S3 |
| Demonstrated leverage over direct investigation | not started; the outcome may be negative | S4 |
| Verified intervention | not started | S5 |
| Continuous world model | blocked on S4 and DN-D1 | Track C |

L9 readiness does not depend on RevOps M4 completion.
