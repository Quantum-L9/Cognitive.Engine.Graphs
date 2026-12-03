<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, lane-spec, m2-l1, first-proof]
owner: engine-team
status: active
/L9_META -->

# M2-L1 — CEG-local first proof: changed and contradicted evidence (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE)

**Issued by:** CTO session `session_01FYrDGZ1WdUuF6P9Arng2BZ`, 2026-12-03, under operator decision D1. **Repository:** `Quantum-L9/Cognitive.Engine.Graphs`. **Base:** fetched `origin/main` at lane start (contains M2-L0).
**Inputs:** `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md` (M2-P01, M2-P02, M2-P08 rows; proposed lanes M2-L1, M2-L2) and `FIRST-PROOF.md` (steps, fixture F0, flags, failure points F0–F11). This lane merges the census's M2-L1 and M2-L2 and the P08 tenant step into one CEG-local slice.

## Objective

Prove on a real, disposable Neo4j, through CEG's own `handle_sync` and `handle_match` (handler path; no Gate, no EIE), with the proof configuration of FIRST-PROOF.md set explicitly per test (never a default change):

1. **P01** — an enriched fact at a higher `sync_version` that the score reads changes the ranking of two candidates whose own scalars are fixed, in the independently computed direction.
2. **P02 contradiction** — the same fact is then contradicted (a) by an observed value that wins precedence and (b) by an enriched value at `sync_version` n+1; ranking follows the current value; a lower version is refused as `stale_sync_version`.
3. **P02 dependent inference (characterization)** — with the graph-read trigger on and a recording Gate double, an accepted finding whose premise is superseded so the rule no longer fires is pinned exactly as today: obligation `no_findings`, `accepted_*` retained, **no emission**, the written-back inferred value still stored and still influencing evaluation. This is evidence for operator decision D3 (F8/F9), not a claim of withdrawal. Name the test as a characterization of a recorded gap.
4. **Observed truth and history** — an independent observed field is byte-identical across all steps; an outcome recorded after step 1 keeps its match fingerprint after the contradiction; the caller-side reproduction record of each step reproduces its ranking.
5. **P08** — an enriched row for another tenant changes nothing in this tenant's graph, ranking or obligations.

## Fixture (F0)

Extend the TEST_ONLY **synthneutral** pack minimally so a provenance-governed, versioned field is a score input and the rule output `region` can influence ranking (for example a declared score term or gate reading `region` against a request field), keeping every existing synthneutral behaviour and test intact. Record the new digest in `TEST_ONLY.json` with a revision note (r9) that names the change and states that EIE's cartridge counterpart must mirror it (the EIE CTO owns that; CEG does not edit EIE). If changing synthneutral would break an existing EIE-coupled expectation that cannot be kept, stop with a `CTO-QUESTION` (the alternative is an action-proof variant for the CEG-local leg only).

## Write paths

- `tests/fixtures/test_only_packs/synthneutral/spec.yaml`, `tests/fixtures/test_only_packs/TEST_ONLY.json`
- `tests/integration/m2_first_proof/**` (new; disposable testcontainers Neo4j; reuse the AG-SLICE-1 harness patterns in `tests/integration/action_graph/conftest.py` by import, not by copy where possible)
- `tests/unit/test_m2_*.py` (new)
- Existing tests that the synthneutral change touches: `tests/unit/test_pack_provenance.py`, `tests/unit/test_sync_provenance.py`, `tests/unit/test_sync_version_guard.py`, `tests/integration/test_unlive_contract_refusal.py`, `tests/unit/test_unlive_contract_refusal.py`, `tests/integration/test_sync_provenance_precedence.py`, `tests/integration/test_sync_version_guard.py` — only to keep them truthful; never weaken an assertion.
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L1/**` (this spec, `EVIDENCE.md`)
- `docs/campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/CENSUS.md` — status lines only, pointing rows at this lane's evidence.

Read-only: `engine/**`, `chassis/**`, every other test, EIE, Gate. **No engine change in this lane.** A demonstrated engine gap beyond F8/F9 is a `CTO-QUESTION` with its failing test.

## Acceptance

- L1-1 (P01): real-Neo4j test `test_p01_enriched_fact_with_higher_sync_version_reranks_eligible_candidates` reverses the order of two fixed-scalar candidates in the independently computed direction; scores equal an independent oracle.
- L1-2 (P02 contradiction): observed-precedence and higher-version enriched contradictions each make ranking follow the current value; a lower `sync_version` is refused as `stale_sync_version` with nothing written.
- L1-3 (P02 inference characterization): `test_p02_accepted_finding_losing_support_emits_nothing_and_keeps_the_writeback` pins `no_findings`, retained `accepted_*`, zero emissions on the recording Gate double, the inferred value still stored and its effect on ranking — labelled as the recorded F8/F9 gap awaiting D3.
- L1-4: an independent observed field is byte-identical across all steps; an outcome recorded after the P01 step keeps its fingerprint after contradiction; each step's caller-side reproduction record reproduces its ranking.
- L1-5 (P08): an enriched row for another tenant changes nothing here (graph, ranking, obligations).
- L1-6: every flag a test needs is set explicitly in that test; defaults unchanged; the pack change is minimal, its digest and r9 note recorded; every existing test in the write paths passes, named by id; nothing skipped, xfailed or weakened.
- L1-7: `EVIDENCE.md` maps each FIRST-PROOF step 3–6 (CEG-local) to test ids, states what is NOT claimed (Gate transport, EIE intake/consumption, write-back by EIE — the test seeds it), and lists the rail hand-off package (pack, flags, per-step expected outcomes) for the EIE CTO.
- L1-8: `make validate` and `make check` pass at the lane head.

## Scope stops

No engine change; no default change; no Gate or EIE edit. F8/F9 stay recorded gaps pending D3.
