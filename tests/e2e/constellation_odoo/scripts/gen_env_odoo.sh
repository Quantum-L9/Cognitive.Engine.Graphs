#!/usr/bin/env bash
# Extend a Constellation rail env file (Gate's gen_env.sh output) with the Odoo
# consumer identity. Writes a NEW file; the base file is not modified.
#
#   gen_env_odoo.sh <base run.env> <out odoo.env>
#
# The base rail signs ed25519 (Gate gen_env.sh, operator decision DGR5 = A), and
# it already generates Odoo's consumer pair: L9E2E_ODOO_KEY (private, raw 32
# bytes base64) and L9E2E_ODOO_VERIFYING_KEY (public). This script reuses that
# pair for key id odoo-e2e; it generates no signing key of its own.
#
# Secrets generated here:
#   L9E2E_ODOO_PG_PASSWORD  Odoo's database password
#   L9E2E_SDKNODE_KEY       the SDK minimal node's secret (key id sdk-node-e2e;
#                           used only by compose.sdk-participation.yml, which has
#                           NOT been moved to the ed25519 caller-policy rail)
# Derived maps (keys are key ids, values are PUBLIC ed25519 keys):
#   L9E2E_GATE_VERIFYING_KEYS_JSON       Gate keyring: gate/eie/ceg + odoo-e2e
#   L9E2E_ODOO_GATE_VERIFYING_KEYS_JSON  what Odoo needs to verify Gate: gate-e2e
#
# sdk-node-e2e is not in Gate's keyring: staging Gate refuses a verifying key
# that has no caller policy, and only the SDK participation overlay gave it one.
set -Eeuo pipefail

BASE="${1:?base env file (from Gate gen_env.sh) required}"
OUT="${2:?output env file required}"

python3 - "$BASE" "$OUT" <<'PY'
import json, os, secrets, sys

base_path, out_path = sys.argv[1], sys.argv[2]
env = {}
for line in open(base_path):
    k, sep, v = line.strip().partition("=")
    if sep:
        env[k] = v.strip("'")

required = ("L9E2E_ODOO_KEY", "L9E2E_ODOO_VERIFYING_KEY", "L9E2E_VERIFYING_KEYS_JSON")
missing = [name for name in required if not env.get(name)]
if missing:
    sys.exit("FATAL: the base env file has no " + ", ".join(missing)
             + "; regenerate it with Constellation.Gate tests/e2e/docker/scripts/gen_env.sh")
sdknode_key = secrets.token_hex(32)
pg_pw = secrets.token_urlsafe(18).replace("-", "x").replace("_", "y")
node_ring = json.loads(env["L9E2E_VERIFYING_KEYS_JSON"])
if "gate-e2e" not in node_ring:
    sys.exit("FATAL: L9E2E_VERIFYING_KEYS_JSON has no gate-e2e public key")
gate_ring = {**node_ring, "odoo-e2e": env["L9E2E_ODOO_VERIFYING_KEY"]}

extra = {
    "L9E2E_ODOO_PG_PASSWORD": pg_pw,
    "L9E2E_SDKNODE_KEY": sdknode_key,
    "L9E2E_GATE_VERIFYING_KEYS_JSON": json.dumps(gate_ring),
    "L9E2E_ODOO_GATE_VERIFYING_KEYS_JSON": json.dumps({"gate-e2e": node_ring["gate-e2e"]}),
}
old_umask = os.umask(0o077)
try:
    with open(out_path, "w") as fh:
        for line in open(base_path):
            fh.write(line if line.endswith("\n") else line + "\n")
        for k, v in extra.items():
            fh.write(f"{k}={v}\n")
finally:
    os.umask(old_umask)
print(f"wrote {out_path}")
print("key_ids=gate-e2e,eie-e2e,ceg-e2e,odoo-e2e (ed25519, one keypair per identity; only public keys are shared)")
print("secrets_printed=false")
PY
