<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, qualification-readiness]
owner: engine-team
status: active
/L9_META -->

# CTO handoff: CEG KGE qualification readiness

**Outcome:** I dispositioned all 12 of audit two's defects (D1–D12) against audit one's 39 findings. That left 9 findings that are new or extend audit one (NF-01..NF-09). Qualification experiments E1–E4 run today in scratch against CEG's own `CompoundE3D`. On planted structure they show **no demonstrated leverage** over deterministic baselines. No repository was changed and parking is preserved.

Revision: CEG main `d453bad4`. Status: candidate, non-authoritative.

## What is true

- **Duplicates.** D1, D2, D4, D7 and D9 are fully covered by audit one (KGE-004, -029, -009/-011, -024/-025/-026/-031, -002/-035). The first agent owns them and nothing here adds a second obligation (`reconciled_audit_delta.yaml`).
- **Extensions.** D3 and D5 extend audit one: type-compatible candidates (NF-05) and calibration dataset identity (NF-02). D6 is new as NF-01 (SciPy undeclared). D8 is already documented as a spec echo. D10 is covered by a recorded #642 retention (`BROAD_EXCEPT_BOUNDARIES.md:160`, D22).
- **First agent.** Its scope is read-only recon at `c2093da0`. No CEG PR (#738, #767, #768, #773, #774, #776) touches `engine/kge/`, so there is no overlap with this package.
- **Repair witnesses.** 13 strict-xfail witnesses encode the repairs that qualification needs. All 13 fail on main for their named reason (checked with `--runxfail`). 3 parking controls and 12 harness tests pass. Each witness flips to XPASS when its repair lands; that flip is the dependency signal (`qualification_dependency_graph.yaml`).
- **E1 (link prediction).** 3 seeds, filtered MRR:

  | Arm | Filtered MRR |
  |---|---|
  | CompoundE3D | 0.272 / 0.202 / 0.207 |
  | TransE (same class) | 0.277 / 0.187 / 0.170 |
  | Best baseline, Adamic-Adar | 0.252 |

  Paired delta for CompoundE3D vs Adamic-Adar is +0.020, CI [−0.058, 0.100]. CompoundE3D vs TransE is −0.004.
- **E2 (reproducibility).** The same seed under a different `PYTHONHASHSEED` gives different parameters (MRR 0.272 vs 0.216). The KGE-004 repair must be accepted across hash seeds.
- **E4 (calibration).** Platt fitted on VALID gives TEST ECE 0.032 vs 0.152 uncalibrated. A NumPy reference agrees with SciPy to 1e-6.
- **E3 (ICP).** Global AUC: activity 0.878, `score_against_icp` 0.627, profile cosine 0.514. On this fixture, conversion is partly planted as activity, so this proves the harness, not real-data value.
- **Cold start.** The shipped `score_against_icp` returns 0.0 for all six cold-start accounts.

## New correctness findings, for you (`additional_findings.yaml`)

| Id | Finding | Ask |
|---|---|---|
| NF-01 | SciPy imported at `compound_e3d.py:501`, absent from `pyproject.toml`/`uv.lock` | Decide: declare SciPy, or use a NumPy fit. Coordinate with the MATH-CTO SciPy lane |
| NF-02 | Calibration stores no dataset identity or independence proof | Assign (extends KGE-023) |
| NF-03 | Unknown ICP candidate → 0.0 (NaN at alpha=0). KGE-022's expected value "0.0 or an error" would keep that | Direct the KGE-022 repair to the **refusal / explicit-unknown** branch |
| NF-04 | `score_against_icp` puts an account centroid in tail position of an arbitrary relation; semantics are uncontracted | Rule on intended ICP semantics |
| NF-05 | Negative and evaluation candidates ignore relation domain | Protocol now; a production change only if assigned |
| NF-06..09 | Outlier leverage, no divergence monitor, no event time stored (blocks temporal data), no product test for `calibrate_platt` | Informational / assign |

## What must be decided (not agent-decidable)

- **DEC-DATA (Founder):** data-use authorization for real customer and outcome data. No contract exists. This blocks E5 and E6.
- **DEC-OUTVOC:** one mapping across the three outcome vocabularies.
- **DEC-ICPSEM:** ICP semantics (NF-04).
- **DEC-SCIPY:** SciPy owner (NF-01).
- **DEC-HIST:** read-only unshallow of Meta and Topology, or GHCR tag read. This blocks engineering qualification. History today is about 100 commits, and Topology has only 16 DEPENDS_ON edges.

## Bounded write authorization requested (DEC-WRITE)

Independence is demonstrated: the work touches no `engine/` file, no file in an open PR, no file in the first agent's repair scope, and not `engine/scoring/pareto.py`. On approval, I would land only:

1. `tools/kge_qualification/` holding the metrics, split and receipt code from `acceptance_witnesses/qual_lib.py`. It reuses `tools/release_eval.py` and `tools/release_benchmark.py` scaffolding.
2. `tests/fixtures/kge_qualification/synthetic_commerce.py`.
3. `tests/kge_qualification/`: the repair-dependency witnesses (strict xfail) and the harness tests.

There would be no production code, no flag change and no dependency change. It would be published via `make pr`. Until that is approved, everything stays in scratch.

## What is unknown

- UNKNOWN: whether any arm beats the deterministic baselines on real temporal data. No real data was used.
- UNKNOWN: Topology runs degraded this session (session dependency UNPROVEN).
- NOT RUN: the full CEG test suite. Only the scratch witnesses (28 tests) ran.

## Package map

| File | Content |
|---|---|
| `reconciled_audit_delta.yaml` | D1–D12 dispositions and overlap ownership |
| `additional_findings.yaml` | NF-01..NF-09 with file:line evidence |
| `qualification_dependency_graph.yaml` | repairs → witnesses → experiments → decisions |
| `mathematical_qualification_plan.yaml` | pre-registered E1/E2/E2b/E4/E9 and dry-run results |
| `temporal_benchmark_plan.yaml` | as-of splits, leakage controls, data source options |
| `ICP_qualification_plan.yaml` | I1–I6 and dry-run results |
| `commercial_qualification_plan.yaml` | Quantum Match C1–C3 and stop rule |
| `engineering_qualification_plan.yaml` | Meta/Topology E7 and the history blocker |
| `existing_capability_reuse_matrix.yaml` | reuse vs missing, landing homes |
| `experimental_fixtures/` | deterministic planted temporal commerce graph |
| `acceptance_witnesses/` | harness, adapter, runners, witnesses, receipts |
