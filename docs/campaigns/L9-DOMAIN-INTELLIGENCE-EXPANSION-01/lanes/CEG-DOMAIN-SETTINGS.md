<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaign, lane, config, domain-settings]
owner: engine-team
status: active
/L9_META -->

# CEG-DOMAIN-SETTINGS: a domain can have its own values for four settings

## What it must do

- `l9-ops` can run with `RELATIONSHIP_WITHDRAWAL_ENABLED`, `WITHDRAWN_EDGES_EXCLUDED_ENABLED`,
  `SYNC_STALE_ROW_GUARD_ENABLED` and `MATCH_FACT_STATUS_ENABLED` on, while every other domain keeps exactly the
  process values.
- One setting holds it, `DOMAIN_SETTING_OVERRIDES`. An unknown setting name, a wrong type or an unknown domain stops the
  start.
- What one setting requires of another is checked on the values each domain ends up with.
- Every reader asks for the domain it works for. Pack files and their digests do not change.

How it works and how to switch it off again: `docs/FEATURE_GATES.md`, "Domain settings".

## Where each reader gets its domain

| Reader | Setting | Domain |
|---|---|---|
| `engine/gates/compiler.py` exclusion and traversal gates | withdrawn edges | the compiled pack |
| `engine/traversal/assembler.py`, `engine/scoring/assembler.py` | withdrawn edges | the compiled pack |
| `engine/handlers.py` evidence paths, blocking nodes, step and gate evidence, row boundary, fact plan | withdrawn edges | the matched pack |
| `engine/gds/scheduler.py`, `engine/gds/node_similarity.py`, also before choosing the native projection | withdrawn edges | the scheduler's own pack, whose id is also the job's database |
| `engine/resolution/resolver.py`, `engine/resolution/similarity.py` | withdrawn edges | the domain id they are built with |
| `engine/causal/attribution.py`, `engine/causal/serializer.py` | withdrawn edges | their pack |
| `engine/kge/lifecycle.py` training read | withdrawn edges | its `domain_id` argument |
| `engine/handlers.py` relationship sync | withdrawal | the synced pack |
| `engine/scoring/graph_evidence.py` | withdrawal | the database it reads, which is the domain id |
| `engine/sync/generator.py` node sync | stale row guard | the synced pack |
| `engine/handlers.py` match and subgraph | fact status | the asked pack |

**Readers that use the process value because no domain is at hand: none.** The architecture guard holds that list
(`PROCESS_VALUE_READERS` in `tests/architecture/test_withdrawn_reader_coverage.py`).

**Caches of compiled statements: none.** The pack cache holds packs, not statements, and each domain has its own
graph-job scheduler. Every statement is built when it is asked for, from the values of its domain.

## Not in this lane

The values for the deployment contract, the qualification on a real graph, and the two settings #986 switched on.
