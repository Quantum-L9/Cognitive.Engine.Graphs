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

## [2.10.0] - 2027-01-01 — L9 answers say whether a fact still holds, and outcomes reach L9

Minor release. For PlasticOS, candidates, scores and order are those of 2.9.0, and its pack stays 1.11.1-reviewed
byte for byte. `l9-ops` is served as 0.12.0-reviewed instead of 0.8.0-reviewed, with five settings of its own.

### Before deploying this release

- **`l9-ops` needs a reader that knows the new answers.** A reference no longer has the score part
  `current_statement`, and a reader that asks for it refuses the answer.
- **Going back to 2.9.0 makes ended facts of `l9-ops` look current again,** because 2.9.0 does not leave them out.
  Stop the feed of `l9-ops` first: without its settings a load is stored only in part. The run sheet names a
  milder way back.
- **Every match answer gains two keys, for every tenant** (#986). A reader that refuses unknown keys would refuse
  the answer. Gate and Enrichment do not.
- **The PacketStore's PostgreSQL server restarts once,** because its schema file changed (#983). Its data stays,
  and 2.9.0 runs on the changed database too.
- **CEG starts to send traces** to the collector the deployment names (#984).

### `l9-ops` 0.12.0, and settings for one domain (#988, #990)

- **One domain can have its own values for five settings** (`DOMAIN_SETTING_OVERRIDES`): withdrawal of relations,
  leaving out withdrawn ones, the guard against older rows, fact status, and whether `line_provenance` marks rows
  of two writers. Every other domain keeps the process values. CEG refuses to start on an unknown domain, setting
  or value, or on a name given twice.
- **The contract switches the first four on for `l9-ops` and for no other domain,** and the fifth off: one writer
  feeds `l9-ops`, so it loads whatever the two-writer settings of the process are. Each row then says whether its facts
  are `confirmed`, `unconfirmed` or `retired`. Ended ones are not ranked and are listed apart.
- **The breadth score of `l9-ops` counts confirmed capabilities only,** and the score of a reference no longer
  says whether the newest packet states it. The status beside it does. Where nothing has changed since the load,
  rows and order stay, and the score of each reference is 0.4 lower.
- **`l9-ops` accepts outcomes** and proposes weights from 20 of them on. No weight moves by itself.
- No fact of `l9-ops` ends until the published packets say how completely a source was read.

### On now, in the deployment contract (#986)

- `OUTCOME_EVALUATION_BINDING_ENABLED`: `match` answers with `match_id`, equal to `query_id`. An outcome may name the
  evaluation it answers, with `evaluation_id` and `spec_digest` from that answer; then both are stored with it, and
  a pair that does not belong to the served pack is refused. An outcome without them is accepted as before.
- `MATCH_EVALUATION_COORDINATES_ENABLED`: `match` answers with `evaluation`, which names the served pack's version
  and digest and an id for this request. `scoring_meta.weights_used` holds the weight of each score; it was empty.
- With both on, an outcome is stored with the weights CEG used for its match, not with those the caller sent or
  with none. For PlasticOS, CEG may then name a higher weight as what might have gone better after a failure.
- `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED` and `MATCH_KNOWNNESS_ABSTAIN_ENABLED` are stated as `false`, their default.
  The contract outranks the secret store, so a value there no longer puts rows marked not eligible into an answer.

### Changed

- CEG installs the Gate SDK's telemetry extra (#984). Each request becomes one step in Gate's trace, with its action,
  packet id and result and never its content. Without a collector nothing starts, and one that does not answer
  costs no request.

### Fixed

- **Erasing a person's packets goes by organization** (#983), no longer by the actor that called. Packets another
  actor stored for the organization are found, and another organization's are left alone. The log names exactly
  the packets that were deleted. An answer says `no_packets_erased` when none was, and lists under `remains` what an
  erasure does not reach. Erasure stays off (`GDPR_ERASURE_ENABLED`).

### Tools outside the service

- `tools/lower_topology_packets.py` links a dependency that names only a package to the repository that publishes it
  (#985). What an earlier load wrote stays.
- `tools/lower_contract_impact.py` finds a node by the contracts it was built against (#982).
- `make test-fast` is short again, and the tests every pull request should run are named in `.l9/pr-always-run.json` (#980).

## [2.9.0] - 2027-01-01 — The outcome loop is on; fact status is there, switched off

Minor release with two parts. **CEG starts to store what it answers and to learn from outcomes** (#977): eight
settings are now on by default and PlasticOS is served as 1.11.1-reviewed instead of 1.10.0-reviewed. And packs
can track whether a fact is still true; that part is off and no served pack uses it. `l9-ops` stays
0.8.0-reviewed, byte for byte.

### Before deploying this release

- **Deploying it starts storing, from the first minute.** Every request CEG handles and its answer go whole into the PacketStore, the
  PostgreSQL server that has stood unused since 2.6.2. That covers every tenant and every action, sync batches
  included, and any personal data in them. Nothing deletes old rows, so the database and its backups grow; treat
  both as sensitive. To switch it off, set `PACKET_STORE_ENABLED: "false"` in `.l9/deployment.yaml`.
- **Storing never costs an answer** (#981). It adds about 5 ms to a request and at most 2 seconds when the
  database does not answer; then CEG leaves it alone for 10 seconds. What is not stored in that time is lost.
  Each loss is logged with a running number: `PacketStore: pair not stored … pairs_lost_since_start=…`.
  Known limit: 200 requests at the same moment were all stored; of 1,000, about 300 were not.
- The PacketStore's start script changed in form only, so a deployment places a new copy and restarts that
  PostgreSQL server; its data stays.

### On by default now (#977)

- **Learning from outcomes** (`FEEDBACK_ENABLED`). For a pack that asks for it, as PlasticOS does, `match`
  multiplies the scoring weights by the learned ones in the graph. Where none is stored, scores and order are
  those of 2.8.0.
- **Stored packets and outcomes** (`PACKET_STORE_ENABLED`, `OUTCOME_PERSISTENCE_ENABLED`). An outcome that names
  its match is also noted beside that match in the PacketStore.
- **An outcome keeps the scores CEG recorded for its match** (`OUTCOME_FINGERPRINT_FROM_RECORDED_MATCH_ENABLED`),
  not those the caller sends. Without a stored match the caller's are used, as before.
- **Proposals for new weights** (`SIGNAL_WEIGHT_VALUE_LIFT_ENABLED`, `SIGNAL_WEIGHT_DIMENSION_SCORES_ENABLED`).
  They compare the scores of good and bad outcomes. A proposal is stored and changes no weight.
- **A person decides on each proposal** (`LEARNED_WEIGHT_ADMISSION_ENABLED`). The admin action
  `apply_weight_proposal` puts one into force, and matches change from then on. It can be taken back. It needs
  the right `admin:write`, which the served PlasticOS pack gives to nobody. No weight moves by itself: `LEARNED_WEIGHT_AUTO_APPLY_ENABLED` and `FEEDBACK_BOOST_PROPAGATION_ENABLED` stay off.
- **Weight discovery** (`PARETO_WEIGHT_DISCOVERY_ENABLED`). The admin action `discover_weights` answers once ten
  scored outcomes exist.
- **PlasticOS 1.11.1** adds two sections and changes nothing else. After a failed outcome CEG stores up to three
  scenarios of what might have gone better (`counterfactual`). `decision_arbitration` names the nine scores that
  weight discovery weighs; it does not order matches. Each match answer gains one key, `pareto.arbitration`.

### Added, off by default

- **Fact status in `match`** (`MATCH_FACT_STATUS_ENABLED`, #944). A pack may declare which facts an answer
  rests on. Each row then says whether its facts are `confirmed`, `unconfirmed` or `retired`, and candidates
  whose facts have all ended are listed apart. It stands beside the score and changes no ranking.
- **Fact status in `subgraph`** (#961), with the same setting. Each edge has the status of its fact, a
  retired fact is left out and counted, and the answer says when `max_hops` cut it. The action itself stays
  off.
- **Stale rows** (`SYNC_STALE_ROW_GUARD_ENABLED`, #944). A sync endpoint that asks for it skips a node row
  older than the stored one and counts it in `stale_count`.
- DomainSpec schema 2.3.0: the optional `factstatus` block and a sync endpoint's `staleguard`. Packs without
  them load as before.
- `staleguard` may stand on a node that two writers fill (#978).

### Changed

- The deployment contract now states the settings that decide whether old or withdrawn facts count:
  `MATCH_FACT_STATUS_ENABLED`, `SYNC_STALE_ROW_GUARD_ENABLED`, `RELATIONSHIP_WITHDRAWAL_ENABLED` and
  `WITHDRAWN_EDGES_EXCLUDED_ENABLED` are `false`, and `MATCH_FACT_STATUS_LIMIT` is `50`. These are the
  defaults. The contract outranks the secret store, so a value there no longer changes matching. It holds
  for production and staging: trying the proposed `l9-ops` pack on staging needs its own change to the contract.
- With `WITHDRAWN_EDGES_EXCLUDED_ENABLED` on, which it is not, the community and node similarity jobs keep
  their usual way of reading the graph until a relation they read is withdrawn (#972). Before, turning the
  setting on alone changed community ids, and with them scores and order.
- A calibration run ranks its pairs much faster; its results are the same (#948).
- Gate_SDK 1.4.0 to 1.4.1 (#954), telemetry only. Where tracing is on, an execution's attributes stand on the
  span of its request, and a failed answer's span names the error code.
- uvicorn 0.57.0 to 0.58.0 (#903), and the `python:3.12-slim` base image of 2026-12-19 (#921).

### Fixed

- A stored match is found only for its own organization, also when an organization has the name of another
  one's caller (#981). Erasing a person's packets does not compare the organization yet; it is off.
- Every PlasticOS match logged a warning that `>=` does not fit a yes/no property. The comparison is intended
  and the warning is gone (#958). The results are unchanged.

### Removed

- Modules that no code used: `engine/diagnostics`, `engine/personas` and
  `engine/scoring/belief_propagation.py` (#956). No action, setting or pack reached them.

### Tools and packs outside the service

- `tools/lower_topology_packets.py --reconcile` ends a fact that the newest complete reading no longer states
  (#942), and reads a packet whose coverage names no source tree (#972). It needs settings that are off.
- New offline tools: `tools/lower_deployment_receipts.py` (#943, #950), `tools/lower_contract_impact.py`
  (#940, #951, #953) and `tools/lower_ci_findings.py` (#946, #949, #967). The last one is not meant for real
  data yet.
- Proposed pack `l9-ops` 0.12.0 (#938, #978, #979). It is not served.

## [2.8.0] - 2026-12-30 — Production serves the L9 domain

Minor release. The engine's code and image base are those of 2.7.0. Production gets the reviewed `l9-ops`
pack that staging was qualified with, byte for byte. PlasticOS keeps its pack.

### Before deploying this release

- Production's Gate needs its own `l9-ops` keys before a caller can ask, and the feed sends to it only
  then. Until both exist the domain is served and empty.

### Added

- Production declares the `l9-ops` pack. The deployment creates the tenant's database there. Evidence:
  `docs/campaigns/l9-domain-operationalization-01-12-26-26/STAGING-QUALIFICATION.md`.

### Fixed

- **`tools/lower_topology_packets.py` keeps every line that names a repository.** It kept one line per
  file and kind, so a workflow that uses six different actions of one repository showed as one place. A
  line's identity follows its order in the file, so a line that only moves keeps its record, and every
  record that earlier loads wrote keeps its identity.

## [2.7.0] - 2026-12-30 — Staging serves the L9 domain

Minor release. The engine's code is unchanged. Staging gets the reviewed `l9-ops` pack. Production does
not: its pack folder holds only PlasticOS, byte for byte the pack 2.6.2 carries, and it still refuses
`l9-ops`.

### Before deploying this release

- l9-deploy must hold its #245 (a target's own volumes) and #250 (a hyphen in a database name). Older
  versions refuse this contract.

### Added

- Staging has a domain pack folder of its own (l9-deploy ADR 0033), so a pack can be qualified there
  before production has it. `tools/declare_domain_pack.py` takes `--target` and writes one target's
  packs, only below the directory it is run from (#913).
- The deployment creates an `l9-ops` database on both targets, and backup, verify and restore-test cover
  it. In production it stays empty.
- The `l9-ops` design pack holds no statement, name or reference of the Strategic Plan (#910, #912).
- The pack answers what refers to a repository, before it is changed (`repository_references`, #916): the
  kind, the file and line, the revision, and whether the newest packet still says so. A checkout whose use
  is not established is kept apart from a dependency.
- `tools/lower_topology_packets.py` reads Topology Packet 1.4.0 (#914). Its manifest keeps, per
  repository and extractor family, how much of the source the producer read. Nothing is withdrawn on it.

## [2.6.2] - 2026-12-30 — Ready for a second domain pack

Patch release. The engine's code is unchanged; Gate_SDK and five other locked libraries move. No
second pack is served yet, and the PlasticOS pack is byte for byte the one 2.6.1 carries.

### Added

- `tools/declare_domain_pack.py` keeps every other tenant's pack byte for byte when it adds or
  replaces one (#888).
- Production and staging each get a PostgreSQL 16 server for the PacketStore, with its own volumes
  and a 512 MB memory limit (#897). CEG does not use it yet: `PACKET_STORE_ENABLED` stays off, and a
  release is not refused when that server is down. A release is refused when the environment's secret
  store has no `PACKET_STORE_DSN`. The backup commands now include this database.

### Changed

- CEG creates a missing tenant database at start (`AUTO_CREATE_DOMAIN_DATABASE`). Production and
  staging share one pack folder, and boot stops when a pack there has no database, so this setting
  must run on both targets before a second pack is released.
- `l9-ops` joins `TENANT_ALLOWLIST`. No pack is published for it, so its requests are still refused.
- Gate_SDK 1.3.4 to 1.4.0, following its `v1` channel. A refused packet's reason is now logged on
  the node, with secrets redacted. Tracing exists but stays off: its extra is not installed.
- Locked runtime libraries (#902): FastAPI 0.168.4, python-multipart 0.0.37, PyYAML 6.0.5,
  APScheduler 3.11.4, prometheus-client 0.27.0.
- `tools/lower_topology_packets.py`, an operator tool outside the running service, reads Topology
  Packet 1.3.0 beside 1.2.0, lists what moved between two runs, and can name superseded evidence for
  withdrawal (#893, #909).

### Fixed

- Every pull request is analysed by SonarQube again; a head with no measured coverage had ended green
  with no scan (#907).

## [2.6.1] - 2026-12-25 — Production can serve the PlasticOS pack

Patch release. The engine is unchanged; the deployment contract now carries what serving a
tenant needs.

### Added

- The PlasticOS pack 1.10.0-reviewed, approved on #880, is in the deployment contract.
- `tools/declare_domain_pack.py` puts a reviewed, published pack into the deployment contract,
  so the release places its exact bytes on the host (l9-deploy ADR 0017).

### Changed

- Production and staging load packs only from a review receipt, serve only the tenant
  `plasticos`, and apply a pack's distance limit by load weight. Before, nothing in the contract
  said so.
- `NEO4J_URI` and `GATE_URL` come from the secret store (#876). A release whose store lacks them
  is refused and rolled back.

### Security

- The two acceptance workflows other repositories call (`accept-eie-ceg.yml`,
  `accept-gate-seam.yml`) fetch CEG through Core's `trusted-checkout`, which refuses a commit
  that is not on `main`. Before, a caller could name a fork's or a pull request's commit and
  its code would run (code-scanning alerts #1370, #1371).
- `ci-quality.yml` and `nightly.yml` pin Core's `install-consumer-ci` to a full commit instead
  of the moving `v2` tag, and the tests no longer admit the tag (alerts #1093, #1197).

### Fixed

- The same two acceptance workflows no longer raise actionlint `expression` errors
  (alerts #1355, #1356). They still refuse a `ceg_revision` that is not the called workflow's
  own commit.
- `tools/deps/install_locked.sh` tries the download of Core's tool pins again after a lost
  connection, a 429 or a 5xx, three times at most. One HTTP 503 used to fail the whole CI job.

## [2.6.0] - 2026-12-24 — Production on the rebuilt C2

Minor release, and the first that can deploy to the rebuilt C2. New matching and
performance behaviour stays behind its flags; deploying this turns none of them on.

### Added

- Edge predicates can compare the matched relationship with the request: equality with a
  query field, or a query field between two number properties (#866, DomainSpec schema 2).
- A pack can declare a parameter group, a tier table that limits and scores the distance to
  a candidate by one value of the request (#871, #873).
- PlasticOS design pack 1.8.0 matches a load on the line that takes it (#869). Pack 1.9.0
  limits distance by load weight (#872).
- Two flags, both off by default: ensure a request-path constraint once per database (#856),
  and reuse the YAML parse of unchanged verified pack bytes (#857).

### Changed

- **The deployment brings its own Neo4j.** C2 was rebuilt on 2026-12-24 with an empty disk
  and a new SSH host key. The contract pins that key and declares Neo4j 5.15 Enterprise with
  GDS, the `plasticos` database and the pack directory under
  `targets.production.host.prerequisites`; l9-deploy creates them (l9-deploy ADR 0014, 0022,
  0024). The container is now `cognitive-engine-graphs-neo4j`, because l9-deploy accepts only
  names that carry the project id.
- The pack directory starts empty. CEG then runs and serves no tenant until a reviewed pack
  is published into it (`docs/runbooks/domain-pack-publish.md`).

### Fixed

- `GET /v1/ready` answers not ready when Neo4j is down, inbound packets log their correlation
  id, and the image names a numeric user (#865).
- Tenant and capability refusals name themselves instead of a generic validation error (#870).
- A leftover index no longer blocks keyed outcomes or relationship sync (#874). A failed
  concurrent admission constraint names its cause and repair (#860).
- Retiring an entity the graph does not hold no longer fails its batch (#875).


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
