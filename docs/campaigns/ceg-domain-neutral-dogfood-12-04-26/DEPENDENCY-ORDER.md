<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, dependency-order, obligations]
owner: engine-team
status: active
/L9_META -->

# Bounded dependency order

**Principle.** Snapshot intelligence (Track A) depends on nothing outside CEG tests and
read-only compilation. Each later capability starts only after the one before it has shown it
is useful. In particular, continuous lifecycle implementation (Track C) waits for demonstrated
leverage at S4, not merely a successful S3 (operator direction 2026-12-04; FIRST-PROOF.md §7). Nothing in Track A waits for the projection lifecycle, EIE integration, corpus
consolidation, GAP-4 or M2-L9.

```mermaid
flowchart TD
    S0["S0 admission"] --> S1["S1 L9 pack"]
    S0 --> S2c["S2 compile (read-only)"]
    S1 --> S2["S2 lower + materialize"]
    S2c --> S2
    S2 --> S3["S3 evaluation W1–W7"]
    S3 --> S4{"S4 leverage demonstrated?"}
    S4 -- no --> STOP["Record negative result; no Track C/E for L9"]
    S4 -- yes --> S5["S5 authorized intervention + verification"]
    S4 -- yes --> C["Track C continuous world model"]
    S5 --> E["Track E other L9 repositories"]
    B1["B: GAP-4 lane (independent)"] -.improves.-> S3
    B2["B: generic repair only if S1/S3 evidence requires"] -.-> S1
    DQ3["B: M2-L9 / DQ-3 joint decision"] -.-> C
    D1["DN-D1 ownership decision"] --> C
    TC["Topology coverage lowering"] --> C
    D["Track D EIE gap path"] -.after S3.-> S5
```

## Tracks

| Track | Content | Entry condition | Owner |
|---|---|---|---|
| **A** Snapshot intelligence | S0–S5 ([SUCCESSOR-CAMPAIGN.md](SUCCESSOR-CAMPAIGN.md)) | S0 | CEG CTO; independent verifier |
| **B** Generic repairs | GAP-4 response coordinates: independent, can start any time, default-off flag. GR-1..GR-7 ([CENSUS.md](CENSUS.md) §B), only when a Track A lane produces failing evidence. M2-L9 wire form: joint, parallel. | Evidence, or an operator choice for GAP-4 | match contract owner; CEG engine team; CEG and EIE for M2-L9 |
| **C** Continuous world model | Ownership decision DN-D1, then Topology coverage lowering, then generic CEG lifecycle mechanisms: snapshot identity and multi-batch atomic reconciliation (harvest IdeaOS mechanics), node and edge retirement, durable restoration, N-source precedence. Then durable synchronization. | S4 leverage demonstrated (replacement or incremental, FIRST-PROOF.md §7) **and** DN-D1 recorded by its owners. A successful S3 alone does not open Track C. Until the successor ADR is admitted, Topology ADR-0041 / ADR-0021 authority is preserved. | Topology, Memory, CEG |
| **D** EIE collaboration | EIE decides the knowledge-gap request form (a new action, or `enrich` carrying a gap payload) and budget ownership. Probe on a local rail with a non-commercial EIE spec. Staging waits on GATE-KEY-01. | S3 exposes a consequential evidence gap | EIE; operator (Gate keys) |
| **E** Other L9 repositories | Repeat S1–S5 for a second subject repository | S5 verified | CEG CTO |

## Mapping to the six operator obligations

| # | Obligation | Where it is satisfied |
|---|---|---|
| 1 | L9 native domain | S1 |
| 2 | Graph synchronization | Snapshot: S2. Continuous: Track C. |
| 3 | Graph intelligence and views | S3 (graph-derived evaluation), S4 (consumption) |
| 4 | Evidence lifecycle | Snapshot-scope node-fact changes: S3 W1/W2. Withdrawal and staleness: Track C plus M2-L9. |
| 5 | Adaptive EIE collaboration | Track D |
| 6 | Recursive improvement proof | S4 (leverage) and S5 (verified intervention) |

## Remaining operator decisions

| Id | Decision | Blocks |
|---|---|---|
| OD-1 | Admit this successor and its protocol; name the independent verifier | S1 |
| OD-2 | Close or fold the unformalized "CEG-M2B-EVIDENCE-INTEGRITY" lanes (#664, #665) | Record hygiene only |
| OD-3 | Target world-model ownership split (recommended: C with B's fact-class split), routed to the Topology and Memory owners ([DECISION-WORLD-MODEL-OWNERSHIP.md](DECISION-WORLD-MODEL-OWNERSHIP.md)) | Track C; not Track A |
| OD-4 | Whether to start the GAP-4 lane now, in parallel | Nothing; it strengthens S3 reproducibility |
| OD-5 | S5 intervention authorization, after S4 | S5 |
| OD-6 | Activation policy for the AG-04R and M2 flags outside tests | Production use only; not this campaign |
