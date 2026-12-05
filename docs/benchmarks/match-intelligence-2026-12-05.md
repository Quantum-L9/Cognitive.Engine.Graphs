<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, benchmarks]
tags: [benchmark, match, feature-gates, diag-bench]
owner: engine-team
status: active
/L9_META -->

# Match intelligence latency — 2026-12-05 (DIAG-BENCH)

`handle_match` p50/p95 with the gate exclusion diagnostics, `blocking_nodes`, and dimension
evidence edges (one-hop and three-hop paths) on and off, on a neutral synthetic tenant of 1k, 10k
and 50k candidates. Reproduce with:

```bash
python -m tools.bench.match_intelligence_bench --sizes 1000,10000,50000 --json <out.json>
```

The harness is [`tools/bench/match_intelligence_bench.py`](../../tools/bench/match_intelligence_bench.py).
It is manual only: it lives outside `tests/`, so pytest never collects it and CI never runs it.

## Hardware caveat

One run on a shared 4-CPU x86_64 Linux cloud container with 15 GB RAM. Neo4j is
`neo4j:5.18-enterprise` in testcontainers on the same host, with default memory settings, no
page-cache tuning, and the client and server competing for the same CPUs. The absolute numbers
are only good for comparing within this table. The **ratios to baseline** and **how cost grows
with tenant size** are the findings; production hardware will shift both the absolute values and
the noise.

## Setup

- **Pack:** the neutral fixture `tests/fixtures/match_profile/match-profile`, loaded through the
  real `handle_sync` path in batches of 500, with a fixed seed (20261205).
- **Graph per N tasks:**
  - Each task SERVES one of max(10, N/200) goals, plus a second with probability 0.3.
  - 20 % of tasks NEED_APPROVAL from one of max(10, N/50) approvals; half of the approvals are
    not granted.
  - Each task USES 0–5 of max(10, N/20) resources and sits in one of 50 categories.
- **Query:** goal `G1`, `top_n` 10. It ranks about N/200 tasks. Every other task reaches the
  exclusion diagnostics, because it fails the `serves_goal` gate.
- **Measurement:** 3 warm-up rounds, then 30 timed rounds. Within each round every configuration
  is run once (interleaved), so drift affects them all alike.
- **Configurations:**
  - Every configuration starts from the shipped defaults, with the consumer contract on.
  - Only the named flags change: `match_gate_exclusion_diagnostics_enabled`,
    `match_gate_blocking_nodes_enabled` and `match_dimension_evidence_edges_enabled`.
  - The "3-hop" pair reboots the engine on the same data. Its spec variant is generated at run
    time and makes the `resource_use` evidence path Task -USES-> Resource <-USES- Task -USES->
    Resource. Each resource is shared by about 50 tasks at every N, so the fan-out per hop stays
    roughly constant as N grows.

## Results

| Tasks | Configuration | p50 ms | p95 ms | p95 / baseline | Rows returned |
|------:|---------------|-------:|-------:|---------------:|--------------:|
| 1,000 | baseline | 14.7 | 24.6 | 1.00x | 10 |
| 1,000 | diagnostics | 29.2 | 51.9 | 2.11x | 30 |
| 1,000 | diagnostics+blocking_nodes | 32.0 | 57.2 | 2.33x | 30 |
| 1,000 | dimension_evidence_edges | 21.8 | 30.8 | 1.25x | 10 |
| 1,000 | baseline (3-hop spec) | 14.9 | 21.0 | 1.00x | 10 |
| 1,000 | dimension_evidence_edges (3-hop path) | 52.0 | 87.1 | 4.15x | 10 |
| 10,000 | baseline | 22.0 | 35.0 | 1.00x | 10 |
| 10,000 | diagnostics | 102.4 | 131.0 | 3.74x | 30 |
| 10,000 | diagnostics+blocking_nodes | 103.3 | 136.2 | 3.89x | 30 |
| 10,000 | dimension_evidence_edges | 29.7 | 61.6 | 1.76x | 10 |
| 10,000 | baseline (3-hop spec) | 22.7 | 29.0 | 1.00x | 10 |
| 10,000 | dimension_evidence_edges (3-hop path) | 68.0 | 111.8 | 3.86x | 10 |
| 50,000 | baseline | 45.6 | 70.2 | 1.00x | 10 |
| 50,000 | diagnostics | 429.7 | 553.3 | 7.88x | 30 |
| 50,000 | diagnostics+blocking_nodes | 393.8 | 564.5 | 8.04x | 30 |
| 50,000 | dimension_evidence_edges | 51.8 | 96.3 | 1.37x | 10 |
| 50,000 | baseline (3-hop spec) | 46.6 | 75.0 | 1.00x | 10 |
| 50,000 | dimension_evidence_edges (3-hop path) | 86.5 | 131.6 | 1.75x | 10 |

Loading through `handle_sync` took 5 s, 17 s and 76 s for the three sizes.

## Findings

1. **Exclusion diagnostics grow with the tenant, not with `top_n`.**
   - The diagnostics add about 15 ms (p50) at 1k tasks, 80 ms at 10k and 384 ms at 50k. From
     10k to 50k that is ×4.8 for ×5 the tasks: linear in tenant size, not superlinear.
   - Diagnostics p95 is already 3.7× baseline at 10k, which is over the 2× threshold.
   - The cause is in the query. It aggregates every candidate's traversal rows (`collect(failed)`)
     before `ORDER BY id LIMIT`, so it evaluates every candidate-label node and every gate, even
     though it returns at most 20 rows.
2. **`blocking_nodes` adds almost nothing on top of the diagnostics.** The difference is within
   noise (0–15 %), because it is computed in the same pass.
3. **Dimension evidence edges are bounded by the returned rows.**
   - A one-hop path adds 6–26 ms at every size.
   - A three-hop path with constant fan-out adds about 40–60 ms (p50) at every size.
   - Neither grows with tenant size here. The three-hop cost does grow with fan-out per hop,
     which this graph holds fixed at about 50 tasks per resource; a hub node with high fan-out
     would cost more.

## Correction (2026-12-05, STATE-RECONCILE-2)

Finding 3 above says a three-hop path "adds about 40–60 ms (p50) at every size". This document's own
results table gives 37.1 ms (1k: 52.0 − 14.9), 45.3 ms (10k: 68.0 − 22.7) and 39.9 ms (50k: 86.5 −
46.6) over the 3-hop baseline, so the correct range is **about 37–45 ms (p50)**. The measurements and
the conclusion (bounded by the returned rows, growing with fan-out per hop) are unchanged. Found by
AUDIT on #709; the runbook's figure is corrected in the same change.

## 2026-12-05 (later) — DIAG-BOUND: diagnostics bounded by the returned rows

`_gate_exclusion_cypher` (`engine/handlers.py`) now walks candidates in id order and judges each
candidate's traversal rows in its own `CALL {}` subquery, so `ORDER BY id LIMIT` stops the walk at
the first excluded candidates. The rows are unchanged. The randomized differential test
[`tests/integration/test_gate_exclusion_bound.py`](../../tests/integration/test_gate_exclusion_bound.py)
compares every response with the pre-change query.

Before and after were measured back to back, on the same host, with the same harness. "Before" is
`origin/main` 91ac5024 and "after" is the DIAG-BOUND branch. The worst-case rows ("most pass") use
`--worst-sizes`: every task serves the queried goal and only ten are excluded, which is fewer than
the diagnostics limit of 20, so the walk still reads every candidate. Same caveat as above: one run
on a shared 4-CPU container.

| Tasks | Configuration | p95 ms before | p95 ms after | p95 / baseline before | after |
|------:|---------------|--------------:|-------------:|----------------------:|------:|
| 1,000 | diagnostics | 48.0 | 31.2 | 1.47x | 1.26x |
| 1,000 | diagnostics+blocking_nodes | 68.0 | 42.4 | 2.08x | 1.71x |
| 10,000 | diagnostics | 135.3 | 36.3 | 4.70x | 1.32x |
| 10,000 | diagnostics+blocking_nodes | 138.5 | 47.9 | 4.81x | 1.74x |
| 50,000 | diagnostics | 507.9 | 56.6 | 6.18x | 1.02x |
| 50,000 | diagnostics+blocking_nodes | 531.7 | 66.3 | 6.47x | 1.19x |
| 10,000 (most pass) | diagnostics | 278.8 | 277.7 | 1.14x | 1.27x |
| 10,000 (most pass) | diagnostics+blocking_nodes | 326.8 | 292.3 | 1.34x | 1.33x |
| 50,000 (most pass) | diagnostics | 1590.4 | 1408.3 | 1.29x | 1.14x |
| 50,000 (most pass) | diagnostics+blocking_nodes | 1484.9 | 1354.5 | 1.21x | 1.10x |

Baseline p95 in the after run was 24.8, 27.5 and 55.5 ms for the typical graph, and 219 and 1235
ms for most pass. In the most-pass graph the ranked match itself scores every task, which is why
the baseline is slow there. The other configurations were unchanged within noise.

PROFILE of the diagnostic query alone, Neo4j 5.18, with a uniqueness constraint and an existence
constraint on `Task.task_id`:

| Graph | db hits before | db hits after | Rows | Plan after |
|-------|---------------:|--------------:|-----:|------------|
| 50,000 typical | 1,422,995 | 1,034 | 20 | `NodeIndexScan` (ordered) → `Apply` → `Limit`; reads 30 candidates |
| 50,000 most pass | 1,385,183 | 1,759,014 | 10 | same plan; reads every candidate |

Findings:

1. **The typical diagnostics cost no longer grows with the tenant.** At 50k it is within noise of
   the baseline (1.02x, down from 6.18x).
2. **Worst case, when fewer candidates are excluded than the limit:** the walk reads every
   candidate, as before. Per-candidate subqueries cost about 27 % more db hits there, but wall
   time is the same or lower (1,408 ms against 1,590 ms at 50k), because blocking nodes are now
   computed for the returned rows only. The scan cap (option B) stays parked unless this case
   shows up in a real tenant.
3. **Without an existence constraint on the id property**, the planner uses a label scan and a
   sort instead of the ordered index scan. Observed with the constraint dropped on the 50k
   most-pass graph: the plan is `NodeByLabelScan` → `Sort` → `Apply` → `Limit` and the rows are
   identical. The sort reads every candidate's id, but each candidate's gates are still judged
   lazily, up to the limit.
