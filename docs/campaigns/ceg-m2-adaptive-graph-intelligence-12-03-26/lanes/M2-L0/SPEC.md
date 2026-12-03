<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, lane-spec, m2-l0, census]
owner: engine-team
status: active
/L9_META -->

# M2-L0 — carryforward and M2 census (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under operator
decision D1 (GO). **Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched
`origin/main` at lane start (at or after `6e593ce0`).
**Governing roadmap:** `docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md` (exit evidence
M2-P01 … M2-P08, failure witnesses, boundaries).

## Objective

1. Close the M3 administrative tail without reopening or re-validating M3.
2. Produce an evidence-bound census of M2-P01 … M2-P08 against current CEG `main` and
   existing receipts, so the CTO can sequence the residual M2 lanes.

## Part A — administrative carryforward

- **A1:** `tests/fixtures/test_only_packs/TEST_ONLY.json`: set
  `synthneutral.eie_cartridge.sha256` to
  `d5cadf038a7ec4c4a1b21cc5da249baf12aba20cec2bd7252c3b772d6a7d2e4e` (EIE `main`
  `0ebdeaeb501e24626d615113720c2acfa41ed417`, file
  `tests/e2e/gate_loop/cartridges/synthneutral/spec.yaml`, last changed in EIE `1a639d1`;
  verified by the CTO from the EIE repository) and add a `revision_note` entry `r8`
  stating the EIE counterpart of r7 (`line_provenance` on Station, EIE #524) is published.
  Update the cartridge `path`/ref fields only if the file records them. Every repository
  check deriving from `TEST_ONLY.json` passes.
- **A2:** `docs/evolution/README.md` and `docs/evolution/M3-CONTEXTUAL-ACTION-INTELLIGENCE.md`:
  replace the "next accepted campaign / not asserted to have passed" status with the
  actual M3 outcome — campaign CEG-ACTION-GRAPH-REALIZATION closed 2026-12-03; PRs
  #649 (A01–A16), #651 (A17–A22 witnesses, consumer map, gap register), #653 (GAP-1/2/3/5
  repaired behind default-off flags; DomainSpec schema 1.5.0), #652 (SYNTH-LP), #650
  (CI-NIGHTLY-CEG); combined-revision receipt verdict pass on `main` `e2f4513b` (static
  setup/validate/check + 337 targeted tests on real Neo4j). State precisely what is NOT
  claimed: A18 behaviour requires the four `match_consumer_*` / `match_gate_exclusion_*`
  flags (default off); A20 is handler-only (Gate leg not exercised); A21's Odoo leg is
  owned by the nightly deep plan; no production activation. Cite the merged lane docs
  under `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/` as the evidence.
- **A3:** preserve GAP-4 as a downstream consumer-contract obligation: record it in
  `docs/evolution/M4-REVOPS-ENABLEMENT.md` (and cross-reference from M3) — request
  `query_id` echo, served spec version/digest and effective weights in the response,
  owner = response-contract owner / RevOps consumer, source
  `docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md` GAP-4.
  Also record the DomainSpec schema 1.4.0 → 1.5.0 downstream re-pin obligation
  (consumers pinning `docs/contracts/data/models/domain-spec.schema.json`).
- **A4:** `docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md`: add a "Campaign" pointer to
  this campaign's directory; do not change its exit-evidence definitions.

## Part B — M2 census (`docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md`)

For each of M2-P01 … M2-P08 give: **status** (satisfied / partially realized / absent /
blocked), **CEG evidence** (file:line at the lane base, existing tests by id, existing
receipts or merged lane docs), **EIE / Gate dependency** (read-only references only; EIE
and Gate are never edited), **gap** (exact missing behaviour), and a **proposed lane**
(bounded, CEG-only, with the discriminating test it would start with). Cover at minimum:

- the A3 graph-read inference trigger and obligation model
  (`engine/feedback/graph_inference_trigger.py`, `docs/FEATURE_GATES.md` "Graph-read
  trigger"), two-writer row contract and line provenance (`engine/sync/row_contract.py`),
  stale-write guard (`sync_version`), health assessment (`engine/health/`), and the
  M3 consumer fields (knownness, missing_evidence, evidence_refs) as they bear on P04;
- withdrawal: what happens in CEG when supporting evidence is contradicted or withdrawn
  (enriched row superseded, observed vs enriched precedence, no-clear protections, the
  "no-findings path retains accepted metadata" witness in the roadmap) — state the exact
  current behaviour with file:line;
- duplicate / echoed evidence (idempotency keys, obligation revision pairs, EIE writeback
  suppression);
- recovery points named by M2-P06 (source commit before obligation recording; target
  consumption before result persistence; idle restart) and what CEG recovers today;
- reproducibility and tenant-negative refusal (P08), reusing M3 evidence by reference
  only.

Also write `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/FIRST-PROOF.md`:
the concrete first proof (new evidence → Gate → CEG materialization → reevaluation
changes ranking in the independently expected direction → evidence contradicted or
withdrawn → CEG stops relying on it → independent observed truth and history intact),
mapped onto existing mechanisms: which CEG sync/trigger paths, which fixture
(prefer the merged AG-SLICE-1 action-graph fixture and the synthneutral pack), which
assertions are CEG-local (real Neo4j, handler path) versus which require the EIE–Gate–CEG
rail run by EIE (and what CEG must hand EIE). Name every point where current CEG
behaviour would make the proof fail.

## Write paths

- `tests/fixtures/test_only_packs/TEST_ONLY.json`
- `docs/evolution/README.md`, `docs/evolution/M2-ADAPTIVE-GRAPH-INTELLIGENCE.md`,
  `docs/evolution/M3-CONTEXTUAL-ACTION-INTELLIGENCE.md`,
  `docs/evolution/M4-REVOPS-ENABLEMENT.md`, `docs/evolution/SOURCE-INDEX.md`
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/**` (this spec as
  `lanes/M2-L0/SPEC.md`, `CENSUS.md`, `FIRST-PROOF.md`)

Read-only: everything else, including `engine/**`, all tests except the JSON above,
EIE, Gate and every other repository. No engine change, no new test in this lane.

## Acceptance

- L0-1: `TEST_ONLY.json` carries the exact EIE cartridge digest above with an r8 note; `make validate` passes and any test that reads `TEST_ONLY.json` passes, named by id.
- L0-2: the evolution docs state M3's actual outcome with PR numbers, merge SHAs and the receipt, and explicitly list what is not claimed; no M3 test is re-run or re-asserted.
- L0-3: GAP-4 and the schema 1.5.0 re-pin are recorded as downstream obligations with owner and source.
- L0-4: CENSUS.md gives every M2-P01 … P08 row a status backed by file:line or test-id evidence at the lane base; no row is marked satisfied without executable evidence; every gap names its smallest CEG-only lane and first discriminating test.
- L0-5: FIRST-PROOF.md maps all six proof steps onto existing mechanisms and names each failure point; CEG-local versus rail-required assertions are separated.
- L0-6: every new tracked `.md` carries a schema-1 L9_META header (C-18); `make validate` and `make check` pass.

## Scope stops

Any finding that a P0x row needs an engine or contract change is recorded as a proposed
lane in CENSUS.md, not implemented. A claim about EIE or Gate behaviour cites their
source read-only; a question for EIE is a `CTO-QUESTION` (the CTO talks to the EIE CTO).
