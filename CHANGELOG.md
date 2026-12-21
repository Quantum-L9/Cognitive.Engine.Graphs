<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [changelog]
owner: engine-team
status: active
/L9_META -->

# Changelog

All notable changes to L9 Engine will be documented in this file.

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.5.2] - 2026-12-21 — Gate-routed matches reach the PacketStore

Patch release. Do not activate the closed loop on v2.5.1: with the PacketStore on, it
loses every Gate-routed match.

### Fixed

- PacketStore: a request whose lineage parent is a packet CEG never stores (every
  Gate-routed request) is now persisted with its response. The `lineage_graph` edge is
  written only when the parent is stored; `packet_store.parent_ids` keeps the parent id.
  Before, `lineage_graph_parent_id_fkey` rolled the pair back, so outcomes recorded
  `scoring_context: none`. No schema, flag or activation change.
- Sync: with typed-row validation on (the default), a node row without an id is refused as
  `SyncRowRejectedError` instead of a namespace error (#846). It was refused before too.
- KGE: the triple extraction for training skips withdrawn relationships when
  `RELATIONSHIP_WITHDRAWAL_ENABLED` and `WITHDRAWN_EDGES_EXCLUDED_ENABLED` are both on. KGE
  stays parked, so nothing that runs today changes.


## [2.5.1] - 2026-12-21 — Post-convergence maintenance release

Patch release of the current merged main line after v2.5.0. This release aligns the
engine, chassis, Gate registration, and package version authorities at 2.5.1; it
contains no new feature or activation change.


## [2.5.0] - 2026-12-09 — First tagged release

First tagged release of the engine (`v2.5.0`), cut from main at the close of the
EIE-CEG-CONV campaign under a feature freeze. `engine.__version__`,
`pyproject.toml`, the chassis `api_version` and the Gate registration
version (`engine/spec.yaml` `node.version`) now all read 2.5.0; before this
they disagreed (0.1.0, 1.1.0, and the 1.2.0 heading below). The 1.2.0 heading and
the untagged history further down were never tagged or published; they are kept
as history. No behaviour changes in this release; every feature flag keeps its
default.

### Security (C-009)
- `tools/cypher_lint.py`: rewritten as an AST scanner that classifies every f-string
  interpolation by syntactic role (quoted value, label, property, parameter name,
  back-quoted identifier, `LIMIT`/`SKIP`, compiled fragment) instead of gating on a
  keyword list; explicit reasoned waivers (`# cypher-lint: allow <reason>`) are
  printed on every run.
- `engine/gates/compiler.py`, `engine/gates/types/all_gates.py`: query parameter
  names are validated with `sanitize_label()`; operators and composite logic pass
  through literal allow-lists; `EnumMapGate` mapping keys/values and GDS equipment
  type names travel as `$parameters` (`BaseGate._bind_param()` / `query_params`).
- `engine/scoring/*`: dimension aliases validated, numeric spec values cast before
  interpolation, `helpfulness`/`importance` builders validate property and
  parameter names.
- `engine/utils/security.py`: `cypher_quoted_ident()` removed; `sanitize_database_name()`
  added for `CREATE DATABASE`.

### Fixed
- `GraphDriver.ensure_database()`: concurrent first-use callers await the single
  in-flight `CREATE DATABASE` instead of racing past a pre-claimed name into a
  database that does not exist yet (CEG-008 follow-up).
- `tests/unit/test_protocol_bodies.py`: enforces the docstring-only Protocol body
  contract — any statement after the docstring fails with its location.

### CI
- The consumer-local `l9-analysis.yml` workflow is not restored; organization
  analysis stays owned by `l9-ci-core` (`Analyze (central Core)`).

## [1.2.0] - 2026-03-10 — KGE Mathematical Core Hardening

### Patches Applied
- `transformations.py`: Added `Shear` class (5th CompoundE3D primitive)
- `ensemble.py`: Fixed `_borda_count()` normalization bug (literal `0` replaced with actual rank index)
- `ensemble.py`: Added `_rrf_score()` to `RankAggregationEnsemble`
- `ensemble.py`: Added `compute_entropy_confidence()` to `MixtureOfExpertsEnsemble`
- `compound_e3d.py`: Added `_head_ops`, `_tail_ops`, `_platt_alpha`, `_platt_beta` fields to `__init__`
- `compound_e3d.py`: Replaced TransE `_distance()` with CompoundE3D block-diagonal operator scoring (with TransE fallback)
- `compound_e3d.py`: Added `calibrate_platt()` for Platt scaling
- `compound_e3d.py`: Added `build_icp_centroid()` and `score_against_icp()`
- `beam_search.py`: Added `CascadeVariant` dataclass
- `beam_search.py`: Replaced random `_score_candidate()` stub with embedding-based evaluation; added `_stopping_criterion()`
- `assembler.py`: Replaced `_compile_communitymatch()` with soft Jaccard/lift implementation
- `assembler.py`: Replaced `_compile_pricealignment()` with log-ratio distance
- `assembler.py`: Replaced `_compile_temporalproximity()` with multi-signal exponential decay

### Not Changed
- All L9_META headers
- All public API signatures
- PacketEnvelope schema
- DomainSpec YAML structure
- EnsembleResult dataclass
- All existing tests (all must still pass)

## Untagged history (before 1.2.0)

### Added
- 10 gate types: threshold, range, boolean, enum_map, exclusion, self_range, freshness, temporal_range, traversal, composite
- Scoring assembler with geodecay, inverse linear, candidate property computations
- Multi-tenant architecture (database-per-tenant)
- YAML-driven domain specification system
- Bidirectional matching with gate/scoring inversion
- UNWIND-based bulk sync (MERGE and MATCH/SET strategies)
- GDS scheduler for PageRank, community detection, similarity
- ECOA/HIPAA compliance enforcement (prohibited factors, PII handling)
- Audit logging with configurable retention
- Terraform IaC (ECS Fargate, Neo4j, Redis, monitoring)
- Grafana dashboards (API, Neo4j, overview)
- Operational scripts (setup, dev, test, build, deploy, seed, migrate, health)
- 200+ tests with 70%+ coverage target
- Prometheus metrics endpoint
- Docker Compose local dev stack
- Multi-stage Dockerfile

### Domain Packs
- Plastics marketplace (plasticos)
- Mortgage brokerage
- Healthcare matching

## [0.1.0] - 2026-02-28

### Added
- Initial release
- Core engine architecture
- Gate compiler
- Scoring assembler
- Sync generator
- Domain spec loader
