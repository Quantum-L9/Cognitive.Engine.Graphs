<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [deployment, infrastructure, hetzner]
owner: engine-team
status: active
/L9_META -->

# Deployment — L9 Graph Cognitive Engine

## Production Server

The Graph Cognitive Engine is deployed on Hetzner Cloud.

### Server Details

| Property | Value |
|----------|-------|
| **Provider** | Hetzner Cloud |
| **Server Name** | `l9-ceg` |
| **Server ID** | `#123423549` |
| **Plan** | CX33 |
| **IPv4** | `178.104.43.11` |
| **IPv6** | `2a01:4f8:1c19:15e4::/64` |
| **vCPU** | 4 (x86) |
| **RAM** | 8 GB |
| **Disk** | 80 GB Local |
| **Traffic** | 20 TB/month |
| **Cost** | $5.99/month |
| **Labels** | `managed_by: l9agent`, `role: ceg` |

### Network Endpoints

| Service | Endpoint | Port |
|---------|----------|------|
| **API** | `http://178.104.43.11:8000` | 8000 |
| **Health Check** | `http://178.104.43.11:8000/v1/health` | 8000 |
| **Neo4j Browser** | `http://178.104.43.11:7474` | 7474 |
| **Neo4j Bolt** | `bolt://178.104.43.11:7687` | 7687 |

### SSH Access

```bash
ssh root@178.104.43.11
```

### Deployment Path

```
/opt/ceg/
```

The repo is cloned directly on the server and containers are built locally.

### Environment Variables (Production)

`docker-compose.prod.yml` sets the fixed values itself (`L9_ENV=prod`, the SDK
chassis, `NEO4J_URI=bolt://neo4j:7687`, `DOMAINS_ROOT`, ...). Compose refuses to
start until these are set in `/opt/ceg/.env` (never committed; keep the master
copies in the secret store):

```bash
# Generated per deployment (e.g. openssl rand -hex 32)
NEO4J_PASSWORD=<from-secrets>
API_SECRET_KEY=<from-secrets>
L9_SIGNING_KEY=<from-secrets>            # CEG's own packet-signing key; Gate verifies with it
POSTGRES_PASSWORD=<from-secrets>         # Postgres superuser; used only at first init
CEG_APP_DB_PASSWORD=<from-secrets>       # app role the API connects as; URL-safe (hex)
# From Constellation.Gate
GATE_URL=<gate base URL>
GATE_ADMIN_TOKEN=<from-secrets>
L9_GATE_SIGNING_KEY_IDS=<gate ed25519 key id(s), comma-separated>
L9_VERIFYING_KEYS_JSON={"<gate key id>":"<gate verifying key>"}
# Operator-owned domain pack root (absolute host path)
CEG_DOMAINS_DIR=/opt/ceg/domain-packs
```

**Domain packs are not in the image (#400).** Neither `Dockerfile` nor
`Dockerfile.prod` copies a pack directory. `docker-compose.prod.yml` mounts
`CEG_DOMAINS_DIR` read-only at `/app/domains` and sets `DOMAINS_ROOT` to that
path, so the engine serves only what the operator placed there. With an empty
directory the engine starts and serves no domain. The packs kept in this
repository are design and test material and are never a production source.

Production compose sets `DOMAIN_PACK_RECEIPTS_ENABLED=true` (operator
authorization 2026-11-13), so the engine reads the publisher's layout from that
directory and nothing else:

| `DOMAIN_PACK_RECEIPTS_ENABLED` | Layout served | How it gets there |
|---|---|---|
| `true` (production compose) | `<root>/<tenant>/current.json` + `revisions/<sha256>/` | `tools/publish_domain_pack.py` |
| unset / `false` (code default; dev and tests) | `<root>/<tenant>/spec.yaml` | placed by hand |

Consequences for the operator:

- A tenant is served only after its pack is published with
  `tools/publish_domain_pack.py` (`docs/runbooks/domain-pack-publish.md`): a
  named reviewer, an approval reference, the reviewed bytes' SHA-256, and a
  `-reviewed` or `-production` version.
- A hand-placed `<tenant>/spec.yaml` in the mounted directory is **not** read.
  The loader lists no domain for it and the service still reports healthy, so
  check `list_domains` after publishing.
- The receipts are unsigned assertions. The read-only mount and control of who
  may write the pack root remain the deployment's responsibility.
- Confirm the served revision: admin `get_domain` returns `served_revision`
  (`sha256`, `version`, `stage`, `source`) for the tenant, and `list_domains`
  returns `served_revisions` for every admitted tenant. In receipt mode
  `sha256` is the `revisions/<sha256>` directory the pointer named and the
  loader verified; compare it with the `--reviewed-input-sha256` passed to
  `tools/publish_domain_pack.py`, and with the digest other nodes report for
  the same tenant.

Optional, with safe defaults: `NEO4J_USERNAME` (`neo4j`), `L9_SIGNING_KEY_ID`
(`graph-engine-v1`), `POSTGRES_USER` (`l9_owner`), `POSTGRES_DB` (`l9_graph`),
`CEG_APP_DB_USER` (`ceg_app`), `CORS_ORIGINS` (`[]`).

### PostgreSQL (compliance audit store)

The `postgres` service (`l9-graph-postgres-prod`, no published port) holds the
compliance audit log (`packet_audit_log`) and the PacketStore tables
(`packet_store`, `lineage_graph`, `hop_trace`, `delegation_chain`). On first
start with an empty volume it applies `engine/packet/packet_store.sql`, then
`scripts/postgres-init/02_ceg_app_role.sh` creates the app role. The API's
`POSTGRES_DSN` connects as that role, a member of `l9_product`, which may only
`INSERT`/`SELECT` the audit log. The log stays append-only because the API never
connects as the superuser.

PacketStore is on (`PACKET_STORE_ENABLED=true`, `PACKET_STORE_DSN` = the same app
role): every request/response packet pair through Gate is stored with its
lineage, so GDPR erasure also covers packets. `OUTCOME_PERSISTENCE_ENABLED=true`
links recorded match outcomes to their match packets. A store failure is logged,
never a request failure. **No pruning runs:** `prune_expired_packets()` exists in
`packet_store.sql` but nothing schedules it, so the tables grow with traffic.
They hold full packet payloads, including any personal data, so treat this
database and its backups as sensitive. See `docs/FEATURE_GATES.md`.

## Deployment Commands

### Check Server Health

```bash
# API health
curl http://178.104.43.11:8000/v1/health

# Neo4j connectivity
curl http://178.104.43.11:7474

# SSH and check containers
ssh root@178.104.43.11 "docker ps"
```

### Deploy New Version

The one deploy path is [Quantum-L9/l9-deploy](https://github.com/Quantum-L9/l9-deploy). Do not
pull and rebuild on a server by hand.

1. Core's release engine (`Quantum-L9/l9-ci-core` `tools/l9_release`, run by the l9-repo-template
   Release schedule) cuts the `v<MAJOR.MINOR.PATCH>` tag and GitHub Release.
2. Dispatch [`L9 Release`](../.github/workflows/l9-release.yml) on that tag, for `staging` or
   `production`. It publishes one immutable image and sends `l9.release.requested.v2` to l9-deploy.
3. l9-deploy validates the request against [`.l9/deployment.yaml`](../.l9/deployment.yaml),
   requires its protected-environment approval, deploys, runs the profile's health probes and
   rolls back automatically on failure.

### Staging and Production Targets

Both targets of [`.l9/deployment.yaml`](../.l9/deployment.yaml) run on one host. What the contract
sets under `runtime.environment` is the same for both and outranks the secret store, so every value
that differs lives only in the secret store, in the environment each target names:

| | Production (`prod`) | Staging (`staging`) |
|---|---|---|
| `NEO4J_URI` | `bolt://cognitive-engine-graphs-neo4j:7687` | `bolt://cognitive-engine-graphs-staging-neo4j:7687` |
| `GATE_URL` | `http://constellation-gate-app-1:9000` | `http://constellation-gate-staging-app-1:9000` |
| `L9_ENVIRONMENT` | `prod` | `staging` |
| `L9_ENV` | `prod` | `prod` |

- **Store `NEO4J_URI` and `GATE_URL` before the next release to an environment, production
  included.** The contract's `neo4j` probe reads both inside the new container. If one is missing or
  names a host of the other environment, the release fails and rolls back.
- `L9_ENV` is `prod` in staging too. The engine's production refusals (default passwords, a missing
  `TENANT_ALLOWLIST`, a missing pack root) apply only under that value, so with any other value
  staging accepts a configuration that production refuses. `L9_ENVIRONMENT` tells the two apart.
- **The deployment creates each target's database.** l9-deploy makes the Neo4j container, its volume
  and the `plasticos` database that the target declares under `host.prerequisites`, and gives it the
  `NEO4J_PASSWORD` of that target's secret environment. Give staging a password of its own.
- Staging's Neo4j has production's memory settings: up to 1 GB of heap and 512 MB of page cache.
  Both run on one host, and l9-deploy ADR 0013 has no memory line for either yet. Check the host's
  free memory before the first staging release.
- Backup, verify and restore-test follow the target: `cognitive-engine-graphs-neo4j` and
  `/srv/l9/backups/cognitive-engine-graphs/production`, or `cognitive-engine-graphs-staging-neo4j`
  and `/srv/l9/backups/cognitive-engine-graphs/staging`.
- **The domain pack folder is shared.** Both containers mount
  `/srv/l9/config/cognitive-engine-graphs/domains` read-only, because a target cannot have a mount of
  its own. A pack published there reaches staging and production at once, so staging cannot try out a
  pack before production serves it.

### View Logs

```bash
ssh root@178.104.43.11 "cd /opt/ceg && docker compose -f docker-compose.prod.yml logs -f api"
```

### Restart Services

```bash
ssh root@178.104.43.11 "cd /opt/ceg && docker compose -f docker-compose.prod.yml restart api"
```

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    l9-ceg (178.104.43.11)                   │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌─────────────┐  ┌─────────────┐                          │
│  │   API       │  │   Neo4j     │                          │
│  │  :8000      │  │  :7474/7687 │                          │
│  │             │  │             │  │             │         │
│  │ FastAPI +   │  │ Graph DB +  │  │ Cache +     │         │
│  │ Uvicorn     │  │ GDS Plugin  │  │ Sessions    │         │
│  └─────────────┘  └─────────────┘  └─────────────┘         │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

## Monitoring

- **Prometheus Metrics**: `http://178.104.43.11:8000/v1/metrics`
- **Health Check**: `http://178.104.43.11:8000/v1/health`

## Backup & Recovery

Neo4j data is stored in Docker volumes. Backup commands:

```bash
# Backup Neo4j
ssh root@178.104.43.11 "docker exec neo4j neo4j-admin database dump neo4j --to-path=/backups"

# Copy backup locally
scp root@178.104.43.11:/opt/l9-ceg/backups/neo4j.dump ./backups/
```

## Firewall Rules

Managed via Hetzner Cloud Firewall. Required ports:

| Port | Protocol | Source | Purpose |
|------|----------|--------|---------|
| 22 | TCP | Restricted IPs | SSH |
| 8000 | TCP | 0.0.0.0/0 | API |
| 7474 | TCP | Restricted IPs | Neo4j Browser |
| 7687 | TCP | Restricted IPs | Neo4j Bolt |

## Related Documentation

- [Docker Compose (prod)](../docker-compose.prod.yml)
- [Dockerfile (prod)](../Dockerfile.prod)
