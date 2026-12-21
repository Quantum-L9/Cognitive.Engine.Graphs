<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, benchmarks]
tags: [benchmark, joint-selection, milp, math-build]
owner: engine-team
status: active
/L9_META -->

# Joint selection (SciPy MILP) against the default cut — 2026-12-17 (MATH-BUILD PR-2)

This compares the optional joint-selection provider (`engine/scoring/joint_selection.py`, `JOINT_SELECTION_ENABLED`)
with the default method, which is the query's own cut: the first `top_n` by score. The comparison uses six seeded
hard and adversarial instance families. Reproduce with:

```bash
python -m tools.bench.joint_selection_bench --time-limit 2 --reps 3 \
    --json docs/campaigns/cg-drain-12-16/evidence/MATH-BUILD-CEG/joint-selection-bench.json
```

The harness is [`tools/bench/joint_selection_bench.py`](../../tools/bench/joint_selection_bench.py). It is manual,
needs the optional `solver` extra, and is never collected by pytest.
`tests/unit/test_joint_selection_bench.py` runs one slice of it as a test.

## Measured (one run, 3 repetitions; median latency)

Environment: CPython 3.12.13, NumPy 2.5.5, SciPy 1.18.1, x86_64 Linux, 4 CPUs, a shared cloud container. Each
selection has a 2 s wall-clock budget, which covers tie enumeration and the frontier as well as the first solve.

| family | J | n | top_n | default feasible | default obj | MILP method (reason) | MILP obj | nodes | gap | default ms | MILP ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| correlated_knapsack_2budget | no | 120 | 40 | False | 509.6712 | milp (-) | 328.2425 | 3440 | 0.00e+00 | 0.001 | 2005.0 |
| tight_3budget | no | 80 | 20 | False | 183.1968 | milp (-) | 103.6011 | 1 | 0.00e+00 | 0.001 | 270.4 |
| near_ties_budget | no | 60 | 15 | False | 15.0000 | milp (-) | 15.0000 | 1 | 0.00e+00 | 0.001 | 111.2 |
| negative_trap | yes | 40 | 8 | True | -90.8000 | milp (-) | 72.3000 | 1 | 0.00e+00 | 0.001 | 61.3 |
| prerequisite_chains | no | 50 | 20 | False | 163.1222 | milp (-) | 122.4906 | 0 | 0.00e+00 | 0.001 | 11.1 |
| dense_interactions | yes | 45 | 15 | True | 117.2970 | default (time_limit) | 117.2970 | 2 | 4.88e-01 | 0.001 | 2013.7 |

Columns:
- `J`: whether the instance has pairwise interactions. The `handle_match` seam never supplies interactions, so those
  rows test the provider only.
- `default obj` and `MILP obj`: each set's objective, priced by the independent checker.
- `default feasible`: whether the default cut respects the instance's constraints. The default never looks at them.

## What this shows, losses included

- **The default ignores constraints.** On four of the six families its set breaks a budget or a prerequisite. Its
  higher objective there is the value of an infeasible set, not a better answer.
- **Where the default is feasible, the MILP wins only on the interaction trap.** It picks a set worth +72.3 where the
  default's substitutes net −90.8. On `near_ties_budget` the two objectives are equal (15.0) and only the MILP's set
  is feasible.
- **Latency is the MILP's cost.** The default takes microseconds. The MILP takes 12 ms to 2 s, against a request
  budget of 2 s.
- **One instance was not solved at the root node.** `correlated_knapsack_2budget` took 3440 nodes. The first solve
  proved optimality inside the budget; tie enumeration used up what remained, so the run took the whole 2 s.
- **One loss.** `dense_interactions` (45 items, 50 % pair density) hit the time limit with a 48.8 % gap and fell back
  to the default (`fallback_reason: time_limit`). The fallback returned the default's set, which here happened to be
  feasible.
- **The dense instance cannot reach production through the seam.** The seam supplies no interactions, so that family
  exercises the provider alone.

## Modeled (not measured)

- Nothing in the table is modeled.
- The default needs O(1) work after the query.
- The MILP has to cover 2^n subsets, which branch-and-bound searches implicitly. Its cost grows with the number of
  interactions and with constraint tightness, not with n alone. Compare the 3440 nodes at n=120 with 1 node at n=80
  in the table.

## Hardware caveat

These are absolute timings from one shared 4-CPU container. Compare the ratios within this table, not the absolute
values.
