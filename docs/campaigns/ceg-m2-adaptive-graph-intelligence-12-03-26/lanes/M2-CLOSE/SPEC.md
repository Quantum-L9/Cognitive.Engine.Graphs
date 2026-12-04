<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, lane-spec, m2-close]
owner: engine-team
status: active
/L9_META -->

# M2-CLOSE — campaign close-out record

Docs only. Base: fetched origin/main (contains M2-L3 baf8c426). Record what M2 actually delivered: claim only what merged evidence shows, and list each unfinished item as open with its owner and next step.

1. CENSUS.md (docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/):
   - Give each of M2-P01 … M2-P08 a final status line that names the merged lane, PR, merge SHA and test ids:
     - P01/P02: M2-L1 #655 (1ebf9467) and M2-L3 #660 (baf8c426)
     - P03: M2-L4 #656 (bf08e067)
     - P04: M2-L5A #658 (e1504b9c), partial; the conflict carrier is still open
     - P05: M2-L6 #657 (13eb75c6), plus L3-x in #660
     - P06: M2-L7 #659 (8d9a6b56), covering (a) and (c); (b) is EIE-owned
     - P07: EIE-owned, no CEG lane
     - P08: M2-L1 #655
   - Replace text such as "awaiting operator decision D3" with the recorded decisions: D3 JOINT, D4 A, D5 JOINT, D6 C.
   - Do not change any row's evidence text.

2. CLOSE.md (new file, same directory). Sections:
   - **Merged:** #654–#660 with merge SHAs (#654 a56d5428 … #660 baf8c426).
   - **Decisions:** D1 GO, D3 JOINT (retraction contract v1; EIE D15 accepted it 2026-12-03 18:51 EST), D4 A, D5 JOINT (pending EIE D16), D6 C (2026-12-04).
   - **What is claimed:** every capability is behind a default-off flag; list each flag by name. Nothing is activated in production.
   - **What is not claimed:**
     - EIE rail legs beyond N16 M2-FP-1..5a (5b and Gate dedup were not observable on the rail);
     - EIE's emitter halves of the retraction and conflict contracts.
   - **Open**, each with an owner and next step:
     - **M2-L5B**, conflict carrier: CEG side drafted; waits on the EIE operator's D16.
     - **M2-L8:**
       - Louvain tenant isolation and evidence-state filtering, engine/gds/scheduler.py:735-797. The native projection has no `_tenant` filter, so communities cross tenants.
       - A measured edgeless-facility communitymatch delta, engine/scoring/assembler.py:674-725 (0.2 vs 0.5, not yet measured).
     - **M2-L9**, joint relationship-evidence withdrawal (DQ-3):
       - relationship MERGE at engine/sync/generator.py:1315-1330 has no withdrawal path;
       - expires_at is honoured only in engine/scoring/graph_evidence.py:163-184.
     - **G3-1..5**, as answered to EIE on 2026-12-04.
     - The M2-L7 unindexed-sweep limitation is RESOLVED by L3-8 (index `ceg_inference_obligation_sweep`). Say so.
   - Cite the campaign-close integration receipt path and verdict, which I will send.

3. docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md: add one "Outcome" paragraph linking CLOSE.md. Do not change its exit-evidence definitions.

Write paths: only CENSUS.md, CLOSE.md, lanes/M2-CLOSE/SPEC.md, and docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md.

Acceptance:
- C-1: every claim cites a PR, merge SHA, test id or receipt.
- C-2: every open item names its owner and next step.
- C-3: every new .md has an L9_META header; `make validate` and `make check` pass.
