<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [workflow, state]
owner: engine-team
status: active
/L9_META -->

# Workflow State

## PHASE
- 6 (Finalize / handoff)

## Context Summary
- W2-02b: Outcome persistence to PacketStore — `record_outcome()` method integrated, handler wiring added, 16 unit tests deployed.
- Previous: GMP-130 L9 Contract Enforcement System, template-tagged audit harness.

## Active TODO Plan
1. Wire `make audit` into local/dev workflow.
2. Decide whether to fail audits on MEDIUM severity.
3. Decide whether to commit generated `artifacts/` outputs.
4. Configure branch protection for contract-files, contract-scan, lint, test (optional).

## Files in Scope
- `engine/packet/packet_store.py` — record_outcome() method + SQL
- `engine/handlers.py` — W2-02b outcome persistence wiring
- `engine/config/settings.py` — outcome_persistence_enabled flag
- `tests/unit/test_packet_store_outcome.py` — 16 unit tests
- `.env`, `.env.template` — OUTCOME_PERSISTENCE_ENABLED=true

## Test Status
- `python3 -m py_compile` all modified files ✅
- `ruff check --select=E,F` ✅
- `mypy` ✅
- Pre-commit hooks pass ✅

## Recent Changes
- [2026-12-16] [GMP Phase 6, CEG numerical hardening N0-N3] Files: `engine/scoring/pareto.py`, `engine/scoring/calibration.py`, `engine/scoring/weight_discovery.py`, `engine/handlers.py`, `engine/config/settings.py`, `docs/FEATURE_GATES.md`, `tests/fixtures/numerical_golden*.{py,json}`, new unit/property/performance tests | Action: n_samples bounds (flag on), minimize direction fix (flag on), vectorised dominance + batched NDCG + KS bisect, bit-equal to the 8eaa484 golden replay | Tests: targeted pass; full suite not run
- [2026-12-04] [GMP Phase 0, CEG-DOMAIN-NEUTRAL-DOGFOOD, proposed] Files: `docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/*`, `docs/evolution/SUCCESSOR-DOMAIN-NEUTRAL.md`, `docs/evolution/README.md` (appended pointer) | Action: domain-neutral successor roadmap, evidence census, dependency order, acceptance matrix, evaluation protocol, Topology ADR-0041/0021 ownership decision record; docs only, awaiting operator admission | Tests: make validate + make check (see PR)
- [2026-11-08] [prod PacketStore + outcome persistence, operator-approved] Files: `docker-compose.prod.yml`, `tests/architecture/test_prod_postgres_audit_store.py`, `docs/DEPLOYMENT.md`, `docs/FEATURE_GATES.md` | Action: PACKET_STORE_ENABLED, PACKET_STORE_DSN (same l9_product app role) and OUTCOME_PERSISTENCE_ENABLED on in prod | Tests: as ceg_app on the real compose Postgres: packet pair + lineage persisted, re-delivery deduped, cross-tenant read 0, record_outcome True, envelope UPDATE denied
- [2026-11-08] [prod Postgres audit store, operator-approved] Files: `docker-compose.prod.yml`, `scripts/postgres-init/02_ceg_app_role.sh`, `tests/architecture/test_prod_postgres_audit_store.py`, `docs/DEPLOYMENT.md`, `docs/FEATURE_GATES.md` | Action: add internal-only Postgres 16 to prod; schema from packet_store.sql; API POSTGRES_DSN as least-privilege l9_product app role so packet_audit_log stays append-only | Tests: real compose service healthy, CEG AuditLogger.flush_to_store persisted 1 row as ceg_app, UPDATE/DELETE/TRUNCATE/DROP denied, no published port; docker compose config valid and fails closed without secrets
- [2026-11-08] [#423 product_kind node] Files: `.l9/ci.json`, `docs/CI_CONSTELLATION_BOUNDARY.md` | Action: declare `"product_kind": "node"` so Analyze (central Core) blocks on the l9.routing.* Gate routing rules | Tests: schema-valid against l9-ci-core `.l9/ci-consumer.schema.json` ✅, l9-routing.yml (l9-ci-sdk main 9fd4efe) over engine/ chassis/ tools/ scripts/: 0 findings ✅ (loader.py unparsed by semgrep, checked by hand: no HTTP client/peer URL), make validate ✅, make check ✅
- [2026-11-08] [#335 retire Baseline Ratchet caller] Files: `.github/workflows/baseline-ratchet-caller.yml` (deleted), `.l9/baselines/test-quarantine.yml` (deleted), `tools/l9_meta_injector.py`, `tools/packet_envelope_gate.py`, `.github/workflows/ci.yml`, `.github/workflows/terminology-guard.yml`, `.pre-commit-config.yaml`, `.github/CODEOWNERS`, `.l9/baselines/packet-envelope.yml`, `docs/CI_CONSTELLATION_BOUNDARY.md`, `docs/CI_PIPELINE.md`, `.claude/rules/system-state.md` | Action: retire the caller of Core's removed v1 `baseline-ratchet.yml` (failed with no jobs on every push; no ruleset requires its checks); keep the PacketEnvelope ledger, still enforced by the `packet-envelope-prohibited` hook in CI's `precommit` job | Tests: make validate ✅, make check ✅, packet_envelope_gate clean ✅ and blocks a planted PacketEnvelope import ✅
- [2026-11-05] [Core repo execution V2] Files: `.l9/repo-workflow.json`, `Makefile`, `Repo.mk`, `tools/l9_meta_injector.py`, `tools/l9_template_manifest.yaml`, `AGENTS.md` | Action: adopt Core `l9.repo-execution/v2` (make-v1): byte-exact facade Makefile, recipes moved to Repo.mk, repo-setup/validate/check/test leaves; old `test`→`test-docker`, old `check`→`check-fix` | Tests: Core run.py PASS (setup+validate+check+test), unit 1852 passed/1 skipped, make lint ✅, pre-commit ✅
- [2026-10-11] [Stage 2 domain-neutral core, ADR-112] Files: `engine/config/loader.py`, `engine/config/schema.py`, `engine/config/settings.py`, `engine/gds/scheduler.py`, `engine/inference_rule_registry.py`, `engine/models/payloads.py`, `engine/intake/*`, `engine/handlers.py`, `engine/scoring/assembler.py`, `engine/replay/*`, `tools/payload_contract_compiler.py`, `contracts/payloads/*`, `Dockerfile`, `Makefile`, tests + synthetic fixtures | Action: generic fail-closed pack admission, GDS/inference/payload/intake/outcome vocabulary moved to the domain contract, PlasticOS kept as example, IdeaOS hydration BLOCKED (no owner) | Tests: unit/contract suites ✅, ruff ✅, mypy engine ✅ — evidence `docs/audits/2026-10-11-ceg-domain-neutrality-stage2/STAGE2_FINDING_CLOSURE.yaml`
- [2026-04-26] [W2-02b] Files: `engine/packet/packet_store.py`, `engine/handlers.py`, `engine/config/settings.py`, `tests/unit/test_packet_store_outcome.py`, `.env`, `.env.template` | Action: Integrated outcome persistence via /harvest — record_outcome() method, handler wiring, feature flag, 16 unit tests | Tests: py_compile ✅, ruff ✅, mypy ✅
- [2026-03-01] [GMP-130] Files: `tools/contract_scanner.py`, `tools/verify_contracts.py`, `.pre-commit-config.yaml`, `.github/workflows/contracts.yml`, `.coderabbit.yaml`, `CLAUDE.md` | Action: L9 Contract Enforcement System — 20 contracts enforced via pre-commit + CI + CodeRabbit | Tests: verify_contracts ✅, contract_scanner ✅, py_compile ✅
- [2026-03-01] [PHASE 2->6] Files: `tools/l9_template_manifest.yaml`, `tools/audit_rules.yaml`, `tools/audit_engine.py`, `scripts/audit.sh`, `.github/workflows/audit.yml` | Action: Harvested new template-tagged audit harness files via sed-only workflow; no rewrites | Tests: syntax and YAML parse pass

## Decision Log
- ADR-112 (2026-10-11): CEG is domain-agnostic; domain semantics arrive only through `DomainSpec` / `DomainContract`. ADR-103 and ADR-109 superseded in part; IdeaOS hydration stays in CEG dormant until an owner exists.
- Template identification is canonicalized in `tools/l9_template_manifest.yaml` via `tag: "L9_TEMPLATE"` and per-file `tags` metadata.
- Audit metadata includes `meta.L9_TEMPLATE: true` in `tools/audit_rules.yaml`.

## Open Questions
- Should MEDIUM findings fail CI or remain advisory?
- Should `artifacts/` outputs be committed or ignored?

## Next Steps
1. Run integration tests for outcome persistence with PACKET_STORE_ENABLED=true.
2. Test feedback loop end-to-end: match → outcome → PacketStore linkage.
3. Review remaining packs in `current work/04-25-2026/CEG/` for additional extraction candidates.

## Recent Sessions (7-day window)
- ✅ 2026-04-26: W2-02b Outcome Persistence — gap analysis on CEG-Graph Engine pack, extracted record_outcome() + 16 tests via /harvest, added handler wiring + feature flag, deleted historical PR audit docs.
- ✅ 2026-04-26: Quick analysis session — confirmed DomainSpec is NOT superseded (Contract 12 source of truth, 42+ consumers, no replacement candidate). PacketEnvelope→transportPacket supersession is a separate concern.
