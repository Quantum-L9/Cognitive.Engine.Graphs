<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, campaign-pack]
owner: engine-team
status: active
/L9_META -->

# Campaign pack — LAST-MILE-MATCHING-2026-11-30 (CEG)

Audit and validate against this directory. Read in order:

1. CAMPAIGN_CONTRACT.md
2. DECISIONS.md
3. contracts/two-writer-contract-v1.md
4. LANES.md (matrix)
5. lanes/\*.md (one spec per lane)
6. design notes (\*-2026-11-30.md, l-gate-cfg-proposal.md)
7. OPEN_QUESTIONS.md
8. EVIDENCE.md

Cross-repo contracts and operator decisions are owned by the master ledger: Quantum-L9/Cursor-Governance `docs/campaigns/last-mile-11-30-26/MASTER_LEDGER.md` (linked, never forked). Where this pack and that ledger disagree, the ledger wins; raise the difference.

Sessions (2026-12-01): CEG CTO session_013kCcgPNSU367e6rbpkdiEM; master session_013kCcgLQDJ5e32dDYgTPMLB. Pool (cap 4 coding agents + 1 auditor, operator 2026-12-01): A1 session_013kCcgKr7VaCs1wow7ji63w (l-obl-key); A2 session_013kCcgNCn1rtEsfUaKxPypw (l-l10-capture, l-rbac-2); A3 session_013kCcgKAKayo3xPmLeEbW9q (l-records, L-EVAL-CI); auditor session_013kCcgPggaaDBr5K8B1yYgF (l-audit). Predecessors session_017xwbxvkGGiQCojdcojc334 (CTO), session_017xwbxvaCHZNqUUPmnzzuNf (master), session_017xwbxuksCoYpgXyGa9UFhR (auditor): ended 2026-12-01, no transfer.

Rules: no lane dispatched without its spec here on a pushed branch; every ready-to-merge line names its spec path; nothing a decision or proof depends on lives only in a transcript or scratch file.
