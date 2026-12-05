<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, generic-repair, gr-4, close]
owner: engine-team
status: active
/L9_META -->

# GR-4 close: the traversal gate stays one hop (not needed; workaround documented)

**Decision (CTO, 2026-12-05):** close GR-4 as "not needed, workaround documented". There is no code change and no `engine/config/schema.py` change. Track B repairs are pulled by evidence, and no pack or campaign finding is blocked by the one-hop limit. The design below is the reopen plan, should a finding ever need it.

## The limit

| | |
|---|---|
| Compiler | `GateCompiler._compile_traversal` (`engine/gates/compiler.py:883-930`, `main` `d1a08fb`) emits one outbound hop, `EXISTS { MATCH (candidate)-[:E]->(t:L) WHERE t.p = $param }`. With `edgepredicates` it uses `-[rel:E]->` (`:926`). The hop count and direction are fixed. |
| Spec | `GateSpec` (`engine/config/schema.py`) has no field for hop count or direction. Its `pattern` and `condition` fields feed only the legacy `TraversalGate` escape hatch (`engine/gates/types/all_gates.py:371-395`). The live compiler ignores them, and packs that rely on them are withheld (CEG-009). |
| Reader that assumes one hop | GR-EVREF (`engine/handlers.py`: `_traversal_gate_evidence` at `:1085`, consumed by `_edge_evidence_summary_expression` at `:1158`) mirrors each traversal gate as a single relationship variable. The E2 step filter tests `startNode(rel) = candidate`. GATEDIAG is not affected, because a traversal gate fails on a missing path and has no blocking node (`docs/FEATURE_GATES.md`, "Gate blocking nodes"). |

## Evidence that nothing is blocked

| Source | What it says |
|---|---|
| [`CENSUS.md:90`](../../CENSUS.md) | GR-4 "Needed for S1–S3?": **"Possibly. S1 must model edge direction so that required gates are outbound."** |
| [`SUCCESSOR-CAMPAIGN.md:34`](../../SUCCESSOR-CAMPAIGN.md) | The modelling constraint: "Use edge direction so required gates are outbound one-hop traversal gates (CENSUS.md GR-4)". |
| [`lanes/S1/EVIDENCE.md:40-41`](../S1/EVIDENCE.md) | S1 binds `Intervention` to `Objective` with an outbound traversal gate over `ADVANCES`. "Every gate edge is outbound from the candidate." |
| [`ACCEPTANCE-MATRIX.md:24`](../../ACCEPTANCE-MATRIX.md) | Multi-hop structural reach (row 3) is delivered by candidate-anchored `*1..N` traversal steps and scoring expressions, capped by `max_hop_hard_cap` = 10 (`engine/config/settings.py:294`). It is not delivered by gates. |

### Traversal-gate inventory (served packs and fixtures, `main` `d1a08fb`)

| Pack | Gate | Shape | Served |
|---|---|---|---|
| `l9-org`, `l9-org-r` | `advances_objective` | `ADVANCES` → `Objective`, one hop | yes |
| `plasticos` | `polymer_capability_gate`, `fulfills_polymer_gate` | `PROCESSES` / `FULFILLS_POLYMER` → `PolymerFamily`, one hop | yes |
| `action-proof` (AG fixture) | `correct_context`, `correct_target` | `FOR_CONTEXT` → `CommercialContext`, `TARGETS` → `Account`, one hop | test fixture |
| `aios-god-agent`, `executive-assistant`, `repo-as-agent` | `capability_match`, `skill_match`, `code_ownership` | legacy `pattern`, two hops meeting at the query node | no: dormant (`domain.activation: dormant`) |
| `roofing-company` | `service_area` | legacy `pattern`, one hop | no: dormant |

Every served traversal gate is one hop. The only multi-hop gates belong to dormant packs and are written in the legacy `pattern` form, which the live compiler does not honour. Serving one of those packs is a **reopen trigger**.

## Reopen design (smallest extension, not built)

1. **Spec (Ask First, `engine/config/schema.py`).** Add `GateSpec.maxhops: int | None = None`. It must be an integer ≥ 1 and ≤ `settings.max_hop_hard_cap`, and is valid only on `type: traversal`. `maxhops > 1` together with `edgepredicates` is a validation error, so an edge predicate always stays on a single relationship.
2. **Flag.** Add `traversal_gate_multihop_enabled: bool = False` in `engine/config/settings.py`, with a `docs/FEATURE_GATES.md` entry.
3. **Compiler.** With the flag on and `maxhops > 1`, emit `-[:E*1..N]->`. N is a validated integer formatted into the query, because Neo4j accepts no parameter as a variable-length bound. Labels pass `sanitize_label` and values stay `$` parameters. The edge stays outbound. With the flag off, or with `maxhops` unset or 1, the Cypher is byte-identical, pinned by a golden test.
4. **GR-EVREF mirror.** Bind a path, `MATCH p=(candidate)-[:E*1..N]->(t)`, and cite `relationships(p)`. The E2 filter becomes "the first relationship of the path leaves the candidate". This is a no-op with the flag off.
5. **Tests.** Unit tests for each bound and for the hard-cap rejection; flag-off byte identity; a real-Neo4j case where a two-hop gate admits the right candidate and rejects a decoy.

A direction field (GR-4's "outbound only" half) is a separate, independent shape. It would also be Ask First on `schema.py`.
