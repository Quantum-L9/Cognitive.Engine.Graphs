# Constellation Docker rail — Odoo consumer overlay

Adds **IB-Odoo_19** to the Constellation release-set system E2E as a
**consumer**: `Odoo -> Gate -> EIE -> Gate -> Odoo` (and `Odoo -> Gate -> CEG`
for `match`), with Odoo running as a real Odoo 19 server. The addons are
installed by Odoo itself, and the scenarios run inside the real registry through
the same `plasticos_gate` services Odoo uses in production.

This is an **overlay** on Constellation.Gate's rail
(`constellation-gate/tests/e2e/docker/`). It does not copy that rail. Gate,
EIE and CEG are configured exactly as that rail configures them. The only
change on the Gate side is that one consumer key id (`odoo-e2e`) is added to
Gate's verifying keyring.

```
            control_net                        (driver / diagnostics)
                 │
 odoo ── odoo_gate_net ── gate ── gate_eie_net ── enrichment-engine ── eie_data_net
  │                        │                                           (redis, postgres)
odoo_data_net              └──── gate_ceg_net ── graph ── ceg_data_net (neo4j)
 (odoo-db)
```

Odoo shares a network with Gate and nothing else, so it cannot resolve
`enrichment-engine` or `graph`. The rail asserts this both from inside Odoo
(`O_ISOLATION`) and against Docker (`DOCKER_ISOLATION`).

## Files

| File | Role |
|---|---|
| `compose.odoo.yml` | Overlay: `odoo` + `odoo-db`, the `odoo_gate_net` / `odoo_data_net` networks, and Gate's widened keyring |
| `compose.eie-deterministic.yml` | Business-path overlay: recreates only EIE with the in-repo deterministic enrichment source |
| `scripts/build_images_odoo.sh` | Builds `l9e2e/odoo:local` from `IB-Odoo_19/Dockerfile`, plus the declared EIE accommodation (see below) |
| `scripts/gen_env_odoo.sh` | Adds Odoo's own secret and the derived keyrings to the base rail env file |
| `scripts/odoo_driver.py` | Scenarios, run under `odoo shell` against the real registry |
| `scripts/run_odoo_e2e.sh` | Orchestrator: clean slate, boot, scenarios, isolation, logs, verdict |
| `scripts/assert_odoo_evidence.py` | Produces one verdict from one bundle. A missing mandatory check counts as FAIL. |
| `compose.sdk-participation.yml` | SDK participation overlay: the Gate_SDK minimal node on its own Gate-only network, SDK re-registration interval for EIE/CEG |
| `patches/{eie,ceg}-sdk-adoption.diff` | What EIE and CEG change to adopt SDK participation (their own registration loops removed); applied only as a labelled image layer |
| `scripts/sdk_participation_verdict.py` | Writes the P_SDK_* checks and the Gate-restart recovery verdict |
| `scripts/redact_odoo.py` | Redacts evidence and scans for leaks. Every env value is treated as a secret. |
| `results/` | Published runs: one redacted, deterministic `.tar.gz` per run plus `SUMMARY.md` (verbatim verdicts + sha256), next to the base rail's `FINAL_E2E_REPORT.md` |

## Reproduce

```bash
dockerd &                                          # sandbox ships the CLI only
cp "$CA_BUNDLE" <gate>/tests/e2e/docker/ca/ca-bundle.crt    # only where TLS is intercepted
bash <gate>/tests/e2e/docker/scripts/build_images.sh all    # gate, eie, ceg
bash tests/e2e/constellation_odoo/scripts/build_images_odoo.sh all   # odoo (+ eie accommodation if needed)
bash <gate>/tests/e2e/docker/scripts/gen_env.sh /root/l9e2e/run.env
bash tests/e2e/constellation_odoo/scripts/run_odoo_e2e.sh
```

`<gate>` is `Constellation.Gate/constellation-gate`. All five repositories are
expected side by side under `L9_E2E_WORKSPACE` (default `/home/user`).
Evidence goes to `L9_E2E_RECEIPT_DIR` (default `/root/l9e2e/evidence-odoo/<UTC>/`).

## How Odoo is admitted by Gate

Odoo does **not** register with Gate. Registration (`POST /v1/admin/register`,
`X-Admin-Token`) is for workers that *execute* actions. A consumer is admitted
**only** because Gate can verify its packet signature: the key id `odoo-e2e` is
in Gate's `L9_VERIFYING_KEYS_JSON`. On the Odoo side:

| Where | What |
|---|---|
| `ir.config_parameter` | capability switches and `plasticos.gate.org_id` only; no connection setting is read from here |
| process env (never ICP) | what Gate_SDK 1.3.4 reads for ed25519: `GATE_URL`, `L9_NODE_NAME=odoo`, `L9_SIGNING_KEY_ID=odoo-e2e`, `L9_SIGNING_ALGORITHM=ed25519`, `L9_SIGNING_PRIVATE_KEY`, `L9_VERIFYING_KEYS_JSON` (`{"gate-e2e": …}`, Gate's public key), `L9_VERIFYING_KEY_ALGORITHMS_JSON`, `L9_REQUIRE_SIGNATURE=true` |

Gate also needs a caller record for the key (`L9_KEY_ALLOWED_ACTIONS_JSON`): node
`odoo`, kind `consumer`, tenant `plasticos`, actions `converge` and `match`. It
grants no `principals`, as Gate's `deploy/README_DEPLOY.md` documents it. Gate
refuses a packet that names anyone else in its tenant block (R8), so this rail
also proves that Odoo names only its node and tenant (IB-Odoo_19 #851).

The worker nodes' keyrings are **not** widened. EIE and CEG only ever verify
Gate, which re-signs every hop.

## Scenarios

| ID | Kind | Proof |
|---|---|---|
| `O_INSTALL` | mandatory | `plasticos_gate`, `plasticos_enrichment`, `plasticos_matching` installed by Odoo 19 |
| `O_CONFIG` | mandatory | Odoo's own signing check passes, with no secret in ICP |
| `O_ISOLATION` | mandatory | From inside Odoo, only `gate` resolves |
| `O_T1_ROUNDTRIP` | mandatory | Odoo's `send_converge_action` gets a `response` packet carrying EIE's answer, **re-signed by Gate** (`signing_key_id=gate-e2e`) and verified by Odoo. Gate relays the worker's packet, so `source_node` stays `enrichment-engine`: Gate's authority on the return leg is the signature, not the source string. EIE runs unchanged (staging, live provider, no provider egress). |
| `O_T2_OPERATOR_FAIL_CLOSED` | mandatory | The real **Execute** button on an EIE answer that is not `completed` fails closed: never `injected`, and no local fallback |
| `O_B1…B4` | mandatory | With EIE on the deterministic source: Execute leads to `review` with an allowlisted proposal (B1), the partner is untouched before approval (B2), **Inject** writes and blank-fills fields (B3), and a duplicate of one logical operation is served from Gate's idempotency cache (B4) |
| `O_N1` | mandatory | Odoo with signing removed is rejected by Gate |
| `O_N2` | mandatory | Any SDK install with a key id Gate doesn't know is rejected |
| `O_N3` | mandatory | Odoo's key id with the wrong secret is rejected |
| `O_N4` | mandatory | A consumer can't register itself as the owner of `converge` (no admin token) |
| `O_N5` | mandatory | Pointing the SDK at EIE directly can't work: the name doesn't resolve |
| `PROVENANCE_images_and_sdk` | mandatory | Every image carries the revision recorded for its source tree, and all four images contain the same known SDK commit |
| `O_P1` | proposal | Odoo request + a target `schema` from Odoo's own allowlist lands through the real review and Inject path, with one provenance row per written field (proves proposed fix P3) |
| `O_F1` | finding | EIE reports an empty, provider-less result as `completed` |
| `O_M1/M2` | match | `Odoo -> Gate -> CEG match`: M1 uses Odoo's own `MatchRequest` contract, M2 the direction CEG's spec declares |
| `O_G1…G4` | finding | What an **admitted** consumer key can also do (authorization gaps; reported, not gated) |

## Proving a Gate_SDK change (L9-PARTICIPATION-01)

**Not usable at present.** `compose.sdk-participation.yml`, the adoption diffs and the
minimal node's key still assume shared-secret signing and list-shaped caller grants,
and Gate refuses both. `run_odoo_e2e.sh` stops with a message when the mode is asked
for. The text below describes it as it last ran.

```bash
bash tests/e2e/constellation_odoo/scripts/build_images_odoo.sh sdk-participation
L9E2E_SDK_PARTICIPATION=1 bash tests/e2e/constellation_odoo/scripts/run_odoo_e2e.sh
```

`sdk-participation` installs the Gate_SDK checkout's HEAD commit into every
image (from its GitHub archive, so provenance records the commit), applies
`patches/*-sdk-adoption.diff` to EIE and CEG, and builds `l9e2e/sdk-node:local`
from `examples/minimal_node`. The run adds these mandatory checks:

| Check | Proves |
|---|---|
| `P_SDK_NODE_ACTIVE` | EIE, CEG and the minimal node are registered and `/v1/ready` is 200 / `active` on SDK participation |
| `P_SDK_NODE_ROUTABLE` | The minimal node — zero Gate code — is reachable through Gate: its own `sdk-echo` round-trips, Gate-signed |
| `P_SDK_NODE_RECOVERY` | With Gate down, all three turn `/v1/ready` 503 / `degraded`; when Gate returns they re-register and turn 200 / `active` without node code |
| `C_ADMISSION_RECEIPT` | Odoo's own client config + `GateClient.activate()` returns Gate's receipt: `odoo-e2e`, restricted, granted `converge`,`match` |
| `C_REQUIRED_ACTION_MISSING` | Requiring `sync` is a typed `GateAuthorizationError(code="action_not_permitted")` |
| `C_ADMISSION_UNKNOWN_KEY_REJECTED` | A key Gate does not know is refused at admission (400), not mistaken for authorization |
| `C_TYPED_403` | An out-of-scope business call raises `GateAuthorizationError`, not retryable — no consumer classifier needed |

Provenance additionally requires every image to carry the Gate_SDK checkout's
own head.

## Declared deviations

These are read back from image labels and the bundle, and printed in the verdict:

1. **CA layer** per stage, inherited from the base rail (transport only).
2. **EIE dependency layer** (`sqlalchemy[asyncio]`, `alembic`). Each package is added only if a
   probe shows the unmodified EIE image lacks it. At EIE `b583c9e` both are missing:
   - `pip install ".[dev]"` resolves the unpinned `sqlalchemy` to 2.1.x, which no longer pulls in
     `greenlet`, so the container exits before it registers.
   - `alembic` is not declared, so EIE's documented schema step cannot run.

   The layer disappears once EIE declares both — true from EIE `c199c52` (probe: not needed).
3. **EIE `alembic upgrade head`**: from EIE `c199c52` the image entrypoint runs it; the
   orchestrator re-runs it as an idempotent check.
4. **EIE `L9_ENVIRONMENT=test`** for the business phase only. The deterministic source is
   refused in staging, by design. Gate stays `staging` with mandatory signatures.
5. **`plasticos.gate.allow_insecure_http=1`.** Inside the Docker network Gate speaks plain HTTP.
   Integrity comes from ed25519 packet signatures, not TLS.
6. **SDK participation mode only:** the Gate_SDK overlay (`io.l9.e2e.sdk_overlay`) on every
   image and the adoption diffs (`io.l9.e2e.sdk_adoption`) on EIE and CEG. Both disappear once
   the Gate_SDK release is on `@v1` and EIE/CEG adopt it in their own repositories.

## Latest result

See [`FINAL_ODOO_E2E_REPORT.md`](FINAL_ODOO_E2E_REPORT.md) for the diagnosis,
per-check results, findings and the proposed fixes (not applied). Redacted
evidence bundles are under `results/`: the Odoo rail plus both Gate-rail
baselines, pristine and EIE-accommodated. Each is a `.tar.gz` so the PR stays
within CEG's reviewable-size policy. `results/SUMMARY.md` carries each verdict
verbatim and its checksum. Inside the bundles, logs are `*.log.txt`.
