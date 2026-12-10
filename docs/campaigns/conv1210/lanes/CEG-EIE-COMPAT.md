# Lane CEG-EIE-COMPAT — qualify CEG 2.5.0 against the released EIE 3.0.0 (campaign conv1210)

Brief-Kind: builder

## CONTEXT

Convergence Day 2026-12-10, ARCHITECTURE FROZEN, no new features. EIE v3.0.0 is published
(Quantum-L9/Enrichment.Inference.Engine). CEG 2.5.0 source is prepared on CEG main but unreleased
(release-test lane CEG-REL-TEST runs in parallel). Done for this campaign = "CEG released and
EIE-compatible, with evidence". Recover the existing EIE x CEG convergence work first and reuse its
witnesses: CEG #742-#752 (campaign eie-ceg-conv), the handoff/decision register CEG #750/#751, the
closed handoff PRs CEG #739/#740, and Cursor-Governance docs/campaigns/handoffs/. The Gate live seam
(Quantum-L9/Constellation.Gate, workflow live-seam) also runs EIE and CEG together as siblings and is a
consumer of the same contract.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs or Quantum-L9/Enrichment.Inference.Engine, only where an
existing compatibility witness fails (minimum change at its owner), plus the lane spec in the repository
that carries the PR (CEG if nothing needs changing). Read: everything else. Non-goals: no new contract,
no new test framework, no version bump, no release by hand, no skip/xfail.
Stacking base: origin/main.

## SPEC

- Spec file: `docs/campaigns/conv1210/lanes/CEG-EIE-COMPAT.md` (copy this brief's CONTEXT, SCOPE and SPEC into it as the first commit)
- C1: the PR body lists every existing EIE<->CEG compatibility witness (contract tests, schema pins, client/server packet tests, seam tests) with path and owning repository.
- C2: each witness is run against CEG main (2.5.0) with EIE pinned to the v3.0.0 tag (exact commit sha recorded), and the PR body records pass/fail per witness with the command used.
- C3: any failing witness is fixed at its authoritative owner with the minimum change, and the defect is named; if none fail, the PR carries only the lane spec plus the evidence table (qualification record).
- C4: any version pin of EIE inside CEG (or of CEG inside EIE) that does not admit 3.0.0 / 2.5.0 is reported with file and line.
