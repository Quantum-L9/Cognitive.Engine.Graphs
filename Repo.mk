# --- L9_META ---
# l9_schema: 1
# origin: l9-template
# engine: graph
# layer: [build]
# tags: [L9_TEMPLATE, build, commands]
# owner: platform
# status: active
# --- /L9_META ---
# ─────────────────────────────────────────────────────────────
# L9 Graph Cognitive Engine — repository Make implementation
# ─────────────────────────────────────────────────────────────
#
# REPOSITORY-OWNED. The root Makefile is the Core-owned make-v2 facade
# (Quantum-L9/l9-ci-core tools/l9_repo/facades/make-v2.mk), reproduced
# byte-for-byte and validated byte-for-byte by Core's repository verification.
# Never edit the Makefile; it owns help/setup/validate/check/test-fast/test and
# includes this file. Do not redefine any of those six targets here.
#
#   make setup     repo-setup     $(VENV) with runtime + dev + CI requirements
#   make validate  repo-validate  action refs, contract wiring + scan, payload
#                                 contract compiler, C-18 L9_META headers,
#                                 compliance layout, PacketEnvelope ledger,
#                                 uv lock --check
#   make check     repo-check     ruff check, ruff format --check,
#                                 mypy engine/ chassis/ scripts/,
#                                 C-009 cypher-lint (non-mutating)
#   make test-fast repo-test-fast pull-request fallback: the short literal PR_FAST_TESTS list
#   make test      repo-test      whole unit suite: pytest tests/ -m unit (local, nightly)
#   make test-deep                one full plan, not a make-v2 phase. A missing
#                                 Neo4j or Postgres fails it.
#
# On a pull request, merge group or push Core runs setup -> validate -> check ->
# test-fast; on any other event it runs test in place of test-fast. All of them
# run on a plain runner, so no leaf may need Docker or Neo4j. The pre-V2 meanings of
# the two facade names that this file used to define live on under new names:
#
#   make test-docker   the old `make test` (full suite inside the api container)
#   make check-fix     the old `make check` (autofix lint + types + unit tests)
#
# Every other target below is unchanged.

# The four leaves run through one interpreter: $(VENV)/bin/python once
# `make setup` has created it, otherwise the python3 on PATH (an already
# provisioned environment). Override with `make <phase> VENV=/path/to/venv`.
# Resolved when each recipe runs, not when make reads this file: the Core release
# engine runs `make setup validate check test` as ONE invocation, so a parse-time
# choice would pick python3 before setup has created the venv. $(shell) is used
# rather than $(wildcard), whose directory cache can miss a file a recipe created.
VENV ?= .venv
REPO_PY = $(shell test -x "$(VENV)/bin/python" && echo "$(VENV)/bin/python" || echo python3)
# Payload contract compiler gate: a synthetic verification pack and its neutral
# fixtures, so no make gate depends on a product pack under
# tests/fixtures/design_packs/ (Stage 2 follow-up, item 9). The PlasticOS example fixtures are validated by
# tests/unit/test_payload_contract_compiler.py.
PAYLOAD_COMPILER_ARGS := --stdout-only --domains-root tests/fixtures/domains \
	--fixtures-root tests/fixtures/payloads/orbital-logistics --domain orbital-logistics

.PHONY: repo-setup repo-validate repo-check repo-test repo-test-fast
.PHONY: dev dev-build dev-down dev-logs dev-restart health
.PHONY: test-docker test-unit test-integration test-deep seed shell neo4j-shell cypher-lint
.PHONY: local-dbs local-api local-api-legacy local-api-sdk

# ── Core Repository Execution V2 phases (make-v2 ABI) ──────

repo-setup:	## Create $(VENV) if absent or repair its interpreter if it cannot run; install the full profile (project + every group) from uv.lock
	@test -n "$(VENV)" || { echo "repo-setup: VENV is empty" >&2; exit 2; }
	@# No working interpreter (absent, or one that cannot start): move every existing file the
	@# venv module writes (interpreter entries, pyvenv.cfg, .gitignore, activation scripts) aside
	@# under a new unique name, whether or not the directory is already a venv, so nothing is
	@# deleted or overwritten; then create it with a python3 found outside $(VENV). A VENV that is
	@# the checkout itself (or holds .git) is never created or rebuilt automatically.
	@"$(VENV)/bin/python" -c '' 2>/dev/null || { \
	  if [ -e "$(VENV)/.git" ] || [ "$(abspath $(VENV))" = "$(CURDIR)" ]; then \
	    echo "repo-setup: $(VENV) is a checkout and has no working interpreter; set it up by hand" >&2; exit 1; fi; \
	  stamp="unusable-$$(date +%Y%m%dT%H%M%S)-$$$$"; \
	  for f in "$(VENV)/bin/python" "$(VENV)/bin/python3" "$(VENV)"/bin/python3.[0-9]* "$(VENV)/pyvenv.cfg" \
	    "$(VENV)/.gitignore" "$(VENV)"/bin/activate* "$(VENV)/bin/Activate.ps1"; do \
	    case "$${f##*/}" in *.unusable*) continue ;; *) ;; esac; \
	    if [ -e "$$f" ] || [ -L "$$f" ]; then mv -n "$$f" "$$f.$$stamp" && [ ! -e "$$f" ] && [ ! -L "$$f" ] \
	      || { echo "repo-setup: cannot move $$f aside" >&2; exit 1; }; fi; \
	  done; \
	  PATH="$$(printf '%s' "$$PATH" | tr ':' '\n' | grep -vxF "$(abspath $(VENV))/bin" | paste -sd: -)" python3 -m venv --without-pip "$(VENV)"; }
	@UV_PROJECT_ENVIRONMENT="$(abspath $(VENV))" PYTHON="$(VENV)/bin/python" bash tools/deps/install_locked.sh full

repo-validate:	## Action refs, contract files + scan, payload contract compiler, C-18 L9_META headers, compliance layout, PacketEnvelope ledger, uv lock --check
	@echo "── Action references ──"
	@$(REPO_PY) tools/check_action_refs.py
	@echo "── Contract files present + wired ──"
	@$(REPO_PY) tools/verify_contracts.py
	@echo "── Contract violation scan ──"
	@$(REPO_PY) tools/contract_scanner.py
	@echo "── Payload contract compiler validator ──"
	@PYTHONPATH="$${PYTHONPATH:-}:." $(REPO_PY) tools/payload_contract_compiler.py $(PAYLOAD_COMPILER_ARGS)
	@echo "── L9_META headers (C-18) ──"
	@$(REPO_PY) tools/l9_meta_injector.py check
	@echo "── Compliance layout: banned engine files, design-pack DomainSpecs ──"
	@$(REPO_PY) tools/check_compliance_layout.py
	@echo "── PacketEnvelope debt ledger (SDK baseline compare) ──"
	@$(REPO_PY) tools/packet_envelope_gate.py
	@echo "── uv.lock agrees with pyproject.toml ──"
	@UV_PYTHON_DOWNLOADS=never $(REPO_PY) -m uv lock --check

repo-check:	## Non-mutating static gate: ruff check, ruff format --check, mypy engine/ chassis/ scripts/, cypher-lint (C-009)
	@echo "── Ruff lint ──"
	@$(REPO_PY) -m ruff check .
	@echo "── Ruff format (check only) ──"
	@$(REPO_PY) -m ruff format --check .
	@echo "── Type check ──"
	@$(REPO_PY) -m mypy engine/ chassis/ scripts/
	@echo "── Cypher lint (C-009) ──"
	@$(REPO_PY) tools/cypher_lint.py

# Whole unit suite (make-v2 `test`): every `-m unit` test, including the unit
# scoring, match, identity, API, and Gate modules. Core runs it on events other
# than pull requests, merge groups and pushes; pull requests run repo-test-fast.
# An empty collection is pytest exit 5 and fails this leaf. Integration
# and performance run only under test-deep.
repo-test:	## Unit suite (pytest -m unit): no Docker, no Neo4j
	@PYTHONPATH="$${PYTHONPATH:-}:." $(REPO_PY) -m pytest tests/ -m unit --tb=short -q

# make-v2 pull-request fallback (`make test-fast`). On a pull request Core itself picks the
# tests a change can affect (l9-ci-core docs/pr-test-scope.md) and runs the files of
# .l9/pr-always-run.json first. This list is what runs when Core cannot tell what a change
# affects, so it is short: what must never break, and the tests that read whole folders, which
# no selection by file name can find. It is not the unit suite; `repo-test` above is, and it
# runs every night. Why each file is here: docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/
# lanes/DIX-FAST.md. Core's expense judge accepts only a literal, bounded list. A missing path
# fails before pytest runs.
PR_FAST_TESTS := \
	tests/architecture \
	tests/contracts/test_contracts.py \
	tests/contracts/test_domain_spec_schema_version_ledger.py \
	tests/contracts/test_rbac_gate_binding.py \
	tests/unit/test_admin_tenant_binding.py \
	tests/unit/test_capability_tenant_binding.py \
	tests/unit/test_domain_neutrality_acceptance.py \
	tests/unit/test_extension_capture.py \
	tests/unit/test_node_app.py \
	tests/unit/test_packet_store_actor_scope.py \
	tests/unit/test_rbac_required_proofs.py \
	tests/unit/test_scoring.py \
	tests/unit/test_scoring_assembler.py \
	tests/unit/test_viability_plasticos_pack.py \
	tests/unit/test_wave3_capabilities.py

repo-test-fast:	## Short pull-request fallback: the literal PR_FAST_TESTS list, 4 workers (unit, no Docker, no Neo4j)
	@test -n "$(strip $(PR_FAST_TESTS))" || { echo "repo-test-fast: PR_FAST_TESTS selects nothing" >&2; exit 1; }
	@for path in $(PR_FAST_TESTS); do test -e "$$path" || { echo "repo-test-fast: missing $$path" >&2; exit 1; }; done
	@PYTHONPATH="$${PYTHONPATH:-}:." $(REPO_PY) -m pytest $(PR_FAST_TESTS) -m unit -n 4 --tb=short -q

# ── Governance ─────────────────────────────────────────────

.PHONY: start

start:	## Run the full governance session-start pipeline against this repo
	@$(MAKE) -C "$(HOME)/.cursor-governance" start WS="$(CURDIR)"

# ── Docker Compose ─────────────────────────────────────────

dev:	## Start all services (detached)
	docker compose up -d

dev-build:	## Rebuild API image and start
	docker compose up -d --build

dev-down:	## Stop all services
	docker compose down

dev-logs:	## Tail all logs
	docker compose logs -f

dev-restart:	## Restart API only (fast iteration)
	docker compose restart api

# ── Health & Status ────────────────────────────────────────

health:	## Check all service health
	@echo "── API ──"
	@curl -sf http://localhost:8000/v1/health | python -m json.tool || echo "API: DOWN"
	@echo "── Neo4j ──"
	@docker exec l9-graph-neo4j cypher-shell -u neo4j -p l9-dev-password "RETURN 'ok'" 2>/dev/null || echo "Neo4j: DOWN"

# ── Testing ────────────────────────────────────────────────
# `make test` is the facade phase (repo-test above, unit suite, no Docker).

test-docker:	## Run full test suite inside the api container (the pre-V2 `make test`)
	docker compose exec api python -m pytest tests/ -v --tb=short

test-unit:	## Unit tests only (no Neo4j needed)
	docker compose exec api python -m pytest tests/unit/ -v --tb=short

test-integration:	## Integration tests (needs Neo4j)
	docker compose exec api python -m pytest tests/integration/ -v --tb=short

# One deep plan. Not a make-v1 phase and not a pull-request path.
# The deep workflow provides Neo4j and Postgres. CEG_REQUIRE_INTEGRATION=1 turns a
# missing service into a failed test (tests/conftest.py), never a skip.
# coverage.xml is the artifact. Codecov upload is deferred.
test-deep:	## Full plan once (needs Neo4j and Postgres; a missing service fails)
	@echo "deep plan: one pytest catalog; Codecov upload is deferred"
	@PYTHONPATH="$${PYTHONPATH:-}:." CEG_REQUIRE_INTEGRATION=1 $(REPO_PY) -m pytest tests/ -p no:xdist --cov=engine --cov=tools --cov-report=xml:coverage.xml --cov-report=term-missing --timeout=300 --tb=short -v

# ── Release evaluation (CEG #440) ──────────────────────────
# Measure-mode release evaluation: seeds tests/fixtures/eval/ into Neo4j and
# runs the admin `evaluate` subaction through the engine handler path. Needs a
# live Neo4j Enterprise (NEO4J_TEST_URI / NEO4J_TEST_USER / NEO4J_TEST_PASSWORD),
# so it is not part of repo-test; nightly deep-plan wires it (L-EVAL-CI).
# It never deletes: a database holding nodes other than the dataset's own seed
# nodes is refused (tools/release_eval.py --reset is an explicit manual step).
# EVAL_THRESHOLDS=<owner-signed file> switches to enforce mode (breach exits 1);
# without it the receipt records `thresholds: null` and metrics never fail.
EVAL_RECEIPT ?= artifacts/eval/release_eval_receipt.json
EVAL_THRESHOLDS ?=

.PHONY: eval
eval:	## Release evaluation, measure mode (needs Neo4j: NEO4J_TEST_URI); receipt at $(EVAL_RECEIPT)
	@PYTHONPATH="$${PYTHONPATH:-}:." $(REPO_PY) tools/release_eval.py --out "$(EVAL_RECEIPT)" $(if $(strip $(EVAL_THRESHOLDS)),--thresholds "$(EVAL_THRESHOLDS)")

# Release benchmark (CEG #440): tools/release_benchmark.py, measure mode unless
# BENCH_THRESHOLDS names an owner-signed limits file (a breach then exits 1).
# Needs Neo4j Enterprise from NEO4J_URI / NEO4J_PASSWORD (NEO4J_USERNAME defaults
# to neo4j) and an empty `orbital-logistics` database; it deletes only its own
# relbench- nodes. Exit 2 is a setup/measurement error with no receipt.
BENCH_RECEIPT ?= artifacts/eval/release_benchmark_receipt.json
BENCH_THRESHOLDS ?=

.PHONY: bench
bench:	## Release benchmark, measure mode (needs Neo4j: NEO4J_URI); receipt at $(BENCH_RECEIPT)
	@PYTHONPATH="$${PYTHONPATH:-}:." $(REPO_PY) tools/release_benchmark.py --output "$(BENCH_RECEIPT)" $(if $(strip $(BENCH_THRESHOLDS)),--thresholds "$(BENCH_THRESHOLDS)")

# ── Data Seeding ───────────────────────────────────────────

seed:	## Seed domain pack data into Neo4j
	docker compose exec api python -m engine.scripts.seed

# ── Shell Access ───────────────────────────────────────────

shell:	## Python shell inside API container
	docker compose exec api python

neo4j-shell:	## Cypher shell into Neo4j
	docker exec -it l9-graph-neo4j cypher-shell -u neo4j -p l9-dev-password

# ── Local Dev (API outside Docker, DBs in Docker) ─────────

local-dbs:	## Start only Neo4j + Postgres
	docker compose up -d neo4j postgres

local-api:	## Run API locally against Dockerized DBs (SDK chassis; alias of local-api-sdk)
	$(MAKE) local-api-sdk

local-api-legacy:	## Run the legacy dict chassis locally (permitted in L9_ENV=dev|local|test)
	NEO4J_URI=bolt://localhost:7687 \
	NEO4J_PASSWORD=l9-dev-password \
	LOG_LEVEL=debug \
	L9_LIFECYCLE_HOOK=engine.boot:GraphLifecycle \
	L9_CHASSIS=legacy \
	uvicorn chassis.entrypoint:create_app --factory --reload --port 8000

local-api-sdk:	## Run API locally on the SDK chassis (L9_CHASSIS=sdk)
	NEO4J_URI=bolt://localhost:7687 \
	NEO4J_PASSWORD=l9-dev-password \
	LOG_LEVEL=debug \
	L9_LIFECYCLE_HOOK=engine.boot:GraphLifecycle \
	L9_CHASSIS=sdk \
	L9_ENVIRONMENT=local \
	L9_SERVICE_NAME=graph-engine \
	HOST=0.0.0.0 \
	L9_ENFORCE_GATE_ONLY_INGRESS=false \
	L9_REQUIRE_SIGNATURE=false \
	L9_MAX_ATTACHMENTS=0 \
	L9_MAX_ATTACHMENT_SIZE_BYTES=0 \
	L9_ALLOWED_ACTIONS="$$(python3 -c 'from engine.handlers import ACTION_HANDLERS; print(",".join(a for a in ACTION_HANDLERS if a != "enrich"))')" \
	uvicorn chassis.entrypoint:create_app --factory --reload --port 8000

# ── Production ─────────────────────────────────────────────

.PHONY: prod prod-build prod-down prod-logs

prod:	## Start production stack
	docker compose -f docker-compose.prod.yml up -d

prod-build:	## Rebuild + start production stack
	docker compose -f docker-compose.prod.yml up -d --build

prod-down:	## Stop production stack
	docker compose -f docker-compose.prod.yml down

prod-logs:	## Tail production logs
	docker compose -f docker-compose.prod.yml logs -f

# ── VPS Deployment ─────────────────────────────────────────
# GitHub SSOT + env sync + rebuild + healthcheck, native (no wrapper script).
# Config comes from .env.vps at repo root (copy templates/.env.vps.template),
# or override inline: `make deploy VPS_HOST=1.2.3.4`.

.PHONY: deploy deploy-no-rebuild deploy-core deploy-services
.PHONY: deploy-push deploy-pull deploy-sync-env deploy-rebuild deploy-health
.PHONY: guard-vps-host guard-branch

-include .env.vps

VPS_HOST       ?=
VPS_USER       ?= root
VPS_REPO       ?= /opt/ceg
DEPLOY_BRANCH  ?= main
COMPOSE_FILE   ?= docker-compose.prod.yml
CORE_SERVICES  ?= api
ALLOW_NON_MAIN ?= false
SSH_OPTS       := -o BatchMode=yes -o StrictHostKeyChecking=accept-new
SSH_TARGET     := $(VPS_USER)@$(VPS_HOST)

guard-vps-host:	## Fail fast if VPS_HOST is not configured
	@test -n "$(VPS_HOST)" || (echo "❌ Set VPS_HOST (in .env.vps, or: make deploy VPS_HOST=1.2.3.4)"; exit 1)

guard-branch:	## Refuse to deploy from a non-$(DEPLOY_BRANCH) branch unless ALLOW_NON_MAIN=true
	@branch=$$(git rev-parse --abbrev-ref HEAD); \
	if [ "$$branch" != "$(DEPLOY_BRANCH)" ] && [ "$(ALLOW_NON_MAIN)" != "true" ]; then \
		echo "❌ Refusing deploy from '$$branch'. Expected '$(DEPLOY_BRANCH)' (or set ALLOW_NON_MAIN=true)."; \
		exit 1; \
	fi

deploy: guard-vps-host deploy-push deploy-pull deploy-sync-env deploy-rebuild deploy-health	## Full VPS deploy: push -> VPS git reset -> env sync -> full rebuild -> healthcheck

deploy-no-rebuild: guard-vps-host deploy-push deploy-pull deploy-sync-env deploy-health	## Deploy without rebuilding containers (git sync + env sync only)

deploy-core: guard-vps-host deploy-push deploy-pull deploy-sync-env	## Deploy + rebuild only $(CORE_SERVICES)
	$(MAKE) deploy-services SERVICES="$(CORE_SERVICES)"
	$(MAKE) deploy-health

deploy-push: guard-branch	## Stage, commit (if needed), and push the current branch to origin
	git add -A
	@git diff --cached --quiet && echo " = Nothing staged; skipping commit" || git commit --no-verify -m "deploy: $$(date +'%Y-%m-%d %H:%M:%S')"
	git push --no-verify origin HEAD

deploy-pull: guard-vps-host	## Hard-reset the VPS repo to origin/$(DEPLOY_BRANCH) (VPS mirrors GitHub exactly)
	ssh $(SSH_OPTS) $(SSH_TARGET) "cd $(VPS_REPO) && git fetch origin $(DEPLOY_BRANCH) && git reset --hard origin/$(DEPLOY_BRANCH) && git clean -fd"

deploy-sync-env: guard-vps-host	## Sync local .env.vps -> VPS .env (backs up remote first, verifies via sha256)
	@test -f .env.vps || (echo "❌ Missing .env.vps at repo root — copy templates/.env.vps.template and fill in real values."; exit 1)
	ssh $(SSH_OPTS) $(SSH_TARGET) "cd $(VPS_REPO) && (test -f .env && cp -a .env .env.bak.$$(date +%Y%m%d_%H%M%S) || true)"
	ssh $(SSH_OPTS) $(SSH_TARGET) "cat > $(VPS_REPO)/.env && chmod 600 $(VPS_REPO)/.env" < .env.vps
	@local_hash=$$(shasum -a 256 .env.vps | awk '{print $$1}'); \
	remote_hash=$$(ssh $(SSH_OPTS) $(SSH_TARGET) "shasum -a 256 $(VPS_REPO)/.env" | awk '{print $$1}'); \
	if [ "$$local_hash" != "$$remote_hash" ]; then echo "❌ Env sync mismatch ($$local_hash != $$remote_hash)"; exit 1; fi; \
	echo "✅ Env synced (sha256 match)"

deploy-rebuild: guard-vps-host	## Full rebuild on VPS: down -> build -> up -d (set NO_CACHE=1 for a clean build)
	ssh $(SSH_OPTS) $(SSH_TARGET) "cd $(VPS_REPO) && docker compose -f $(COMPOSE_FILE) down --remove-orphans"
	ssh $(SSH_OPTS) $(SSH_TARGET) "cd $(VPS_REPO) && docker compose -f $(COMPOSE_FILE) build $(if $(NO_CACHE),--no-cache,)"
	ssh $(SSH_OPTS) $(SSH_TARGET) "cd $(VPS_REPO) && docker compose -f $(COMPOSE_FILE) up -d --force-recreate --remove-orphans"

deploy-services: guard-vps-host	## Rebuild ONLY $(SERVICES) on VPS, e.g. make deploy-services SERVICES="api"
	@test -n "$(SERVICES)" || (echo "❌ Set SERVICES=\"svc1 svc2\""; exit 1)
	ssh $(SSH_OPTS) $(SSH_TARGET) "cd $(VPS_REPO) && docker compose -f $(COMPOSE_FILE) stop $(SERVICES)"
	ssh $(SSH_OPTS) $(SSH_TARGET) "cd $(VPS_REPO) && docker compose -f $(COMPOSE_FILE) build $(SERVICES)"
	ssh $(SSH_OPTS) $(SSH_TARGET) "cd $(VPS_REPO) && docker compose -f $(COMPOSE_FILE) up -d --force-recreate $(SERVICES)"

deploy-health: guard-vps-host	## Remote healthcheck over SSH (VPS ports may be firewalled externally, so check via localhost on the box)
	@echo "⏳ Waiting 15s for services to settle..."
	@sleep 15
	@echo "── API ──"
	@ssh $(SSH_OPTS) $(SSH_TARGET) "curl -sf http://localhost:8000/v1/health && echo" || echo "API: DOWN"
	@echo "── Neo4j ──"
	@ssh $(SSH_OPTS) $(SSH_TARGET) "curl -sf http://localhost:7474 >/dev/null" && echo "Neo4j: UP" || echo "Neo4j: DOWN"

# ── Cleanup ────────────────────────────────────────────────

clean:	## Remove volumes + containers
	docker compose down -v --remove-orphans

# ── Quality Gates (local, no Docker) ───────────────────────

.PHONY: lint lint-fix typecheck check-fix

lint:	## Ruff lint + format check (no mutation) + MyPy — matches CI's blocking gate
	ruff check .
	ruff format --check .
	mypy engine/

cypher-lint:	## C-009: scan generated Cypher for injection vectors
	python3 tools/cypher_lint.py

lint-fix:	## Autofix: ruff check --fix + ruff format . (run this when `make lint` fails)
	ruff check . --fix
	ruff format .

typecheck:	## MyPy type checking on engine/
	mypy engine/

# `make check` is the facade phase (repo-check above, non-mutating). This is
# the pre-V2 `make check`, unchanged except for its name.
check-fix:	## Full local quality gate (autofix lint + types + unit tests; the pre-V2 `make check`)
	@echo "── Lint (autofix) ──"
	@ruff check . --fix
	@ruff format .
	@echo "── Type Check ──"
	@mypy engine/
	@echo "── Unit Tests ──"
	@PYTHONPATH="$${PYTHONPATH:-}:." python3 -m pytest tests/ -m "unit" --tb=short -q
	@echo "── All checks passed ──"

# ── Agent Verification Gate ────────────────────────────────
# The single command an agent runs to prove a change is complete.
# Mirrors CI's blocking jobs (.github/workflows/contracts.yml) exactly, so a
# green `agent-check` means a green CI. Non-mutating by design — it verifies,
# it does not autofix. Run `make lint-fix` first if formatting fails.

.PHONY: agent-check agent-check-unit contracts-report

contracts-report:	## Contract-to-verification coverage table (scanner rules, tests, docs)
	@python3 tools/contract_report.py

agent-check:	## Agent completion gate: CI's blocking set + audit harness, run locally
	@echo "── [1/8] Action references ──"
	@python3 tools/check_action_refs.py
	@echo "── [2/8] Contract files present + wired ──"
	@python3 tools/verify_contracts.py
	@echo "── [3/8] Contract violation scan ──"
	@python3 tools/contract_scanner.py
	@echo "── [4/8] Payload contract compiler validator ──"
	@PYTHONPATH="$${PYTHONPATH:-}:." python3 tools/payload_contract_compiler.py $(PAYLOAD_COMPILER_ARGS)
	@echo "── [5/8] Lint + format ──"
	@ruff check .
	@ruff format --check .
	@echo "── [6/8] Type check ──"
	@mypy engine/ --config-file=pyproject.toml --ignore-missing-imports --exclude chassis
	@echo "── [7/8] Tests ──"
	@PYTHONPATH="$${PYTHONPATH:-}:." python3 -m pytest tests/ --tb=short -q
	@echo "── [8/8] Contract verification coverage ──"
	@python3 tools/contract_report.py
	@echo ""
	@echo "── Audit harness ──"
	@python3 tools/audit_harness.py
	@echo ""
	@echo "✅ agent-check passed — CI's blocking gates should be green"

agent-check-unit:	## Local agent gate (skips Docker integration/perf): CI's blocking set + audit harness, run locally
	@echo "── [1/8] Action references ──"
	@python3 tools/check_action_refs.py
	@echo "── [2/8] Contract files present + wired ──"
	@python3 tools/verify_contracts.py
	@echo "── [3/8] Contract violation scan ──"
	@python3 tools/contract_scanner.py
	@echo "── [4/8] Payload contract compiler validator ──"
	@PYTHONPATH="$${PYTHONPATH:-}:." python3 tools/payload_contract_compiler.py $(PAYLOAD_COMPILER_ARGS)
	@echo "── [5/8] Lint + format ──"
	@ruff check .
	@ruff format --check .
	@echo "── [6/8] Type check ──"
	@mypy engine/ --config-file=pyproject.toml --ignore-missing-imports --exclude chassis
	@echo "── [7/8] Tests ──"
	@PYTHONPATH="$${PYTHONPATH:-}:." python3 -m pytest tests/ -m "unit" --tb=short -q
	@echo "── [8/8] Contract verification coverage ──"
	@python3 tools/contract_report.py
	@echo ""
	@echo "── Audit harness ──"
	@python3 tools/audit_harness.py
	@echo ""
	@echo "✅ agent-check-unit passed — CI's blocking gates should be green"


# ── L9_TEMPLATE Audit Harness ─────────────────────────────

.PHONY: harness harness-strict harness-baseline audit audit-strict coverage

harness:                   ## Run full audit harness (recommended)
	python3 tools/audit_harness.py
	@echo "Reports in artifacts/"

harness-strict:            ## Audit harness + fail on MISSING spec features
	python3 tools/audit_harness.py --strict

harness-json:              ## Audit harness with JSON output (for CI)
	python3 tools/audit_harness.py --json

harness-baseline:          ## Re-baseline the audit ratchet (tools/audit_baseline.json); commit it deliberately
	python3 tools/audit_harness.py --update-baseline
	@echo "Review and commit tools/audit_baseline.json with the reason for the new numbers."

audit:                     ## Run architecture audit only (legacy)
	python3 tools/audit_engine.py
	@echo "Report: artifacts/audit_report.md"

audit-strict:              ## Architecture audit + spec coverage strict (legacy)
	python3 tools/audit_engine.py
	python3 tools/spec_extract.py --fail-on MISSING

coverage:                  ## Spec coverage matrix only
	python3 tools/spec_extract.py --fail-on NONE
