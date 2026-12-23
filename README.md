<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [readme, overview]
owner: engine-team
status: active
/L9_META -->

# L9 Graph Cognitive Engine

**Evolution roadmap:** [Milestone forms and final RevOps destination](docs/evolution/README.md) — current evidence, EIE collaboration, cross-domain reasoning and multi-tenant acceptance. Capability summaries below do not substitute for milestone or deployed-runtime evidence.

**Domain-agnostic, graph-native matching engine.** Define rules in YAML. Get a deployed, multi-tenant matching API with zero custom code.

[![Tests](https://img.shields.io/badge/tests-200%2B-green)]()
[![Coverage](https://img.shields.io/badge/coverage-70%25%2B-green)]()
[![License](https://img.shields.io/badge/license-proprietary-blue)]()

---

## What It Does

L9 ingests a **domain specification** (YAML) describing entities, gates (hard filters), scoring dimensions (soft ranking), and sync rules — then compiles them into a live matching API backed by Neo4j.

```
YAML Domain Spec → L9 Engine → Multi-Tenant Matching API
```

One engine. Any vertical. No custom code per domain.

### Proven Domains

| Domain | Query Entity | Candidate Entity | Gates | Scoring |
|--------|-------------|-----------------|-------|---------|
| Mortgage Brokerage | Borrower | Loan Product | credit, DTI, LTV, FICO | rate, speed, approval odds |
| Plastics Marketplace | Buyer RFQ | Supplier | polymer, MOQ, certs, geo | price, distance, reliability |
| Healthcare Matching | Patient | Provider | insurance, specialty, panel | distance, availability, rating |

## Quick Start

```bash
# 1. Clone & setup
git clone <repo-url> && cd l9-engine
./scripts/setup.sh

# 2. Start local stack (Neo4j + Postgres + API)
./scripts/dev.sh

# 3. Seed sample data
./scripts/seed.sh plasticos

# 4. Match! (the domain key selects the tenant; plasticos is the sample pack)
DOMAIN_KEY="${DOMAIN_KEY:-plasticos}"
curl -X POST http://localhost:8000/v1/match \
  -H "X-Domain-Key: ${DOMAIN_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"query": {"polymertype": "HDPE", "quantitylbs": 5000, "lat": 33.45, "lon": -84.39}, "top_n": 5}'
```

## Intelligence Features

CEG includes a self-improving intelligence layer that learns from transaction outcomes to refine matching quality over time. Subsystems include outcome-based weight learning, causal edge attribution, entity resolution, and counterfactual scenario generation.

- **Technical details:** [INTELLIGENCE_ARCHITECTURE.md](INTELLIGENCE_ARCHITECTURE.md)
- **Configuration & flag reference:** [docs/FEATURE_FLAGS.md](docs/FEATURE_FLAGS.md)

All intelligence features are disabled by default and activated per-domain via YAML spec flags.

## Architecture

```
┌──────────────────────────────────────────────────────┐
│                    API Layer (FastAPI)                │
│  /v1/match  /v1/sync  /v1/admin  /v1/health         │
├──────────────────────────────────────────────────────┤
│              Tenant Resolver Middleware               │
│         X-Domain-Key → database isolation            │
├──────────┬───────────┬───────────┬───────────────────┤
│  Gate    │  Scoring  │   Sync    │  GDS Scheduler    │
│ Compiler │ Assembler │ Generator │  (PageRank, etc)  │
├──────────┴───────────┴───────────┴───────────────────┤
│                Domain Spec Loader                     │
│           YAML → Pydantic → Compiled Cypher          │
├──────────────────────────────────────────────────────┤
│              Neo4j (multi-database)                  │
└──────────────────────────────────────────────────────┘
```

### Core Concepts

- **Gate** — Hard pass/fail filter compiled to Cypher WHERE clauses. 11 types: threshold, range, boolean, enum_map, exclusion, self_range, freshness, temporal_range, traversal, composite, georadius.
- **Scoring Dimension** — Soft ranking factor (geodecay, inverse linear, etc.) compiled to Cypher WITH expressions. Weighted, direction-scoped.
- **Sync** — UNWIND-based bulk upsert from any source into Neo4j. Handles taxonomy edges, child entities, derived properties.
- **Domain Spec** — Single YAML file defining an entire matching domain: ontology, gates, scoring, sync, compliance.
- **Multi-Tenant** — One engine, N databases. Tenant resolved from `X-Domain-Key` header or subdomain.
- **Bidirectional** — Gates and scoring invert for reverse matching (supplier finds buyers).

## Project Structure

```
l9-engine/
├── engine/                        # Core application
│   ├── api/                       # FastAPI routes + middleware
│   │   ├── app.py                 # Application factory
│   │   ├── routes/                # /match, /sync, /admin, /health
│   │   └── middleware.py          # Tenant resolution, error handling
│   ├── gates/                     # Gate compiler
│   │   ├── compiler.py            # YAML → Cypher WHERE
│   │   └── types/                 # 11 gate type implementations
│   ├── scoring/                   # Scoring assembler
│   │   ├── assembler.py           # Dimensions → Cypher WITH
│   │   └── computations/          # geodecay, inverselinear, etc.
│   ├── sync/                      # Sync generator
│   │   └── generator.py           # UNWIND MERGE/MATCH SET
│   ├── gds/                       # GDS scheduler
│   │   └── scheduler.py           # APScheduler + Neo4j GDS
│   ├── config/                    # Domain spec loader
│   │   ├── schema.py              # Pydantic models
│   │   └── loader.py              # YAML → validated config
│   ├── compliance/                # Regulatory enforcement
│   │   ├── prohibited_factors.py  # ECOA/HIPAA field blocking
│   │   ├── pii.py                 # PII hash/encrypt/redact
│   │   └── audit.py               # Audit logging
│   └── db/                        # Database layer
│       └── neo4j.py               # Async Neo4j driver pool
├── tests/fixtures/design_packs/   # Design and test domain packs (never loaded in production)
│   ├── plasticos/
│   ├── mortgage-brokerage/
│   └── healthcare-matching/
├── tests/                         # 200+ tests, 70%+ coverage
│   ├── unit/
│   ├── compliance/
│   ├── integration/
│   └── performance/
├── iac/                           # Terraform (reusable across repos)
│   ├── main.tf
│   └── modules/
├── dashboards/                    # Grafana JSON dashboards
├── scripts/                       # Operational scripts
├── docker-compose.yml             # Local dev stack
├── Dockerfile                     # Multi-stage production build
├── pyproject.toml                 # Poetry dependencies
├── .env.example                   # Env var template
├── .gitignore
├── .dockerignore
├── CHANGELOG.md
├── LICENSE
└── README.md                      # ← You are here
```

## Infrastructure Requirements

| Component | Version | Required Plugins |
|-----------|---------|------------------|
| Neo4j | 5.15+ Enterprise | APOC, Graph Data Science (GDS) |
| Python | 3.12+ | — |

**Neo4j Plugins:**
- **APOC** — Required for `apoc.coll.intersection`, `apoc.coll.union` (community match scoring)
- **GDS** — Required for Louvain community detection, node similarity, PageRank

Both plugins are auto-installed via `NEO4J_PLUGINS` environment variable in docker-compose.

## Environment Variables

Consistent across all L9 repos. Set in `.env` (local) or SSM Parameter Store (prod).

| Variable | Default | Description |
|----------|---------|-------------|
| `L9_PROJECT` | `l9-engine` | Project/repo identifier |
| `L9_ENV` | `dev` | Environment (dev/staging/prod) |
| `NEO4J_URI` | `bolt://localhost:7687` | Neo4j Bolt URI |
| `NEO4J_USERNAME` | `neo4j` | Neo4j username |
| `NEO4J_PASSWORD` | — | Neo4j password (SSM in prod) |
| `NEO4J_DATABASE` | `neo4j` | Default database |
| `API_PORT` | `8000` | API listen port |
| `API_WORKERS` | `4` | Uvicorn workers |
| `DOMAINS_ROOT` | `./domains` | Path to domain specs |
| `LOG_LEVEL` | `INFO` | Logging level |
| `GDS_ENABLED` | `true` | Enable GDS scheduler |
| `CORS_ORIGINS` | `*` | Allowed CORS origins |

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/v1/match` | Execute matching query |
| `POST` | `/v1/sync/{entity}` | Bulk sync entities |
| `GET` | `/v1/health` | Health check |
| `GET` | `/v1/admin/domains` | List loaded domains |
| `POST` | `/v1/admin/gds/trigger/{job}` | Trigger GDS job |
| `GET` | `/v1/metrics` | Prometheus metrics |

## Development

```bash
# Run tests
./scripts/test.sh              # Full suite + coverage
./scripts/test.sh unit         # Unit only (fast)
./scripts/test.sh compliance   # Compliance only (critical)

# Code quality
.venv/bin/python -m ruff check engine/   # .venv: make setup (uv.lock)
.venv/bin/python -m mypy engine/

# Local monitoring
docker compose -f dashboards/docker-compose.monitoring.yml up -d
open http://localhost:3000     # Grafana (admin/admin)
```

## Deployment

The one deploy path is [Quantum-L9/l9-deploy](https://github.com/Quantum-L9/l9-deploy).
There is no repository-local Kubernetes, Helm, Terraform or Compose deploy.

1. **Release:** Core's release engine (`Quantum-L9/l9-ci-core` `tools/l9_release`, run by the
   l9-repo-template Release schedule) cuts the `v<MAJOR.MINOR.PATCH>` tag, the GitHub Release and
   its assets from `pyproject.toml` and the dated `CHANGELOG.md` section.
2. **Deploy:** dispatch [`L9 Release`](.github/workflows/l9-release.yml) on that tag. It publishes
   one immutable image and sends `l9.release.requested.v2` to l9-deploy, which validates it against
   [`.l9/deployment.yaml`](.l9/deployment.yaml) and waits for its protected-environment approval.

### Production Server

| Property | Value |
|----------|-------|
| **Provider** | Hetzner Cloud |
| **Server Name** | `l9-ceg` |
| **Plan** | CX33 |
| **IP (v4)** | `178.104.43.11` |
| **IP (v6)** | `2a01:4f8:1c19:15e4::/64` |
| **Specs** | 4 vCPU (x86), 8GB RAM, 80GB Disk |
| **Labels** | `managed_by: l9agent`, `role: ceg` |

**Endpoints:**
- API: `http://178.104.43.11:8000/v1/health`
- Neo4j Browser: `http://178.104.43.11:7474`
- Neo4j Bolt: `bolt://178.104.43.11:7687`

## Adding a New Domain

1. Author `<name>/spec.yaml` following the domain spec schema. The packs under
   `tests/fixtures/design_packs/` are examples to start from
   (`_template.yaml`); they are design and test material and are never loaded
   by a deployed engine.
2. For local development, place the pack (with any `seeds/` and `migrations/`)
   in the directory the dev stack mounts: `tests/fixtures/design_packs/` by
   default, or the one `CEG_DOMAINS_DIR` names.
3. Validate it with the engine's own admission check:
   `python tools/validate_domain.py <path>/spec.yaml --complete`.
4. For production, have the spec reviewed (a `-reviewed` or `-production`
   version) and publish it into the operator-owned pack root with
   `tools/publish_domain_pack.py`; see `docs/runbooks/domain-pack-publish.md`
   and `docs/DEPLOYMENT.md`. Runtime images contain no packs, so a domain that
   was not published there is not served.
5. No code change or image rebuild is required.

## License

Proprietary. All rights reserved.
