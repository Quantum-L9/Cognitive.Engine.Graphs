#!/usr/bin/env bash
# Odoo -> Gate -> EIE -> Gate -> Odoo on the Constellation Docker rail.
#
#   bash tests/e2e/constellation_odoo/scripts/run_odoo_e2e.sh
#
# Prerequisites (see ../README.md):
#   * dockerd running; gate/eie/ceg images from Constellation.Gate's
#     build_images.sh; l9e2e/odoo:local from build_images_odoo.sh
#   * sibling checkouts under L9_E2E_WORKSPACE (default /home/user)
#
# L9E2E_SDK_PARTICIPATION=1 proves a Gate_SDK change (L9-PARTICIPATION-01):
# build with `build_images_odoo.sh sdk-participation` first; the run adds the
# SDK minimal node (compose.sdk-participation.yml), expects three registered
# nodes, proves they are active/routable and recover from a Gate outage on SDK
# code alone, and runs Odoo's consumer_sdk phase.
#
# Every run starts from zero (down -v) and writes a secret-free, timestamped
# evidence bundle. The verdict (assert_odoo_evidence.py) is non-zero on any
# mandatory check that failed OR did not run.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAIL="$(dirname "$HERE")"
WORKSPACE="${L9_E2E_WORKSPACE:-/home/user}"
GATE_RAIL="${WORKSPACE}/Constellation.Gate/constellation-gate/tests/e2e/docker"
STATE_DIR="${L9_E2E_STATE_DIR:-/root/l9e2e}"
BASE_ENV="${STATE_DIR}/run.env"
ODOO_ENV="${STATE_DIR}/odoo.env"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
EV="${L9_E2E_RECEIPT_DIR:-${STATE_DIR}/evidence-odoo}/${STAMP}"
mkdir -p "$EV/flows" "$EV/logs"
echo "evidence: $EV"

export L9E2E_ODOO_REPO="${WORKSPACE}/IB-Odoo_19"
export L9E2E_ODOO_SCRIPTS="${HERE}"
# The base rail's graph service mounts CEG's TEST_ONLY rail packs and refuses to
# start without them (Gate tests/e2e/docker/compose.yml; its run_e2e.sh exports
# the same directory). Proof of the rail, not of production.
export L9E2E_CEG_PACK_ROOT="${WORKSPACE}/Cognitive.Engine.Graphs/tests/fixtures/test_only_packs"
[[ -f "${L9E2E_CEG_PACK_ROOT}/plasticos/spec.yaml" && -f "${L9E2E_CEG_PACK_ROOT}/TEST_ONLY.json" ]] \
  || { echo "FATAL: no CEG test-only plasticos pack under ${L9E2E_CEG_PACK_ROOT}" >&2; exit 1; }
SDKP="${L9E2E_SDK_PARTICIPATION:-0}"
if [[ "$SDKP" == "1" ]]; then
  # compose.sdk-participation.yml, the adoption diffs and the sdk-node key still
  # assume the HMAC rail and list-shaped caller grants; Gate refuses both.
  echo "FATAL: SDK participation mode has not been moved to the ed25519 caller-policy rail" >&2
  exit 2
fi
BASE_COMPOSE=(docker compose --env-file "$ODOO_ENV" -f "${GATE_RAIL}/compose.yml" -f "${RAIL}/compose.odoo.yml")
NODES=2
IMAGES=(gate eie ceg odoo)
if [[ "$SDKP" == "1" ]]; then
  BASE_COMPOSE+=(-f "${RAIL}/compose.sdk-participation.yml")
  NODES=3
  IMAGES+=(sdk-node)
fi
echo "sdk participation mode: ${SDKP} (expecting ${NODES} registered nodes)"
DET_COMPOSE=("${BASE_COMPOSE[@]}" -f "${RAIL}/compose.eie-deterministic.yml")

# Every run ends at zero, like the base rail: on any exit path the redacted logs
# are collected (if step 7 did not get to it) and the stack goes down with its
# volumes. L9_E2E_KEEP_STACK=1 leaves it up for debugging. The exit status is
# the run's own.
STACK_STARTED=0
LOGS_COLLECTED=0
LOG_CONTAINERS=(gate eie ceg odoo neo4j)
collect_logs() {
  local c
  for c in "${LOG_CONTAINERS[@]}"; do
    docker logs "l9e2e-$c" > "$EV/logs/$c.log.unredacted" 2>&1 || true
    python3 "${HERE}/redact_odoo.py" "$EV/logs/$c.log.unredacted" "$EV/logs/$c.log" "$ODOO_ENV" || true
    rm -f "$EV/logs/$c.log.unredacted"
  done
  docker ps -a --format '{{json .}}' | grep l9e2e > "$EV/container_state.json" || true
  LOGS_COLLECTED=1
}
rail_teardown() {
  local rc=$?
  trap - EXIT
  trap '' INT TERM HUP
  set +e
  if [[ "$STACK_STARTED" == 1 ]]; then
    [[ "$LOGS_COLLECTED" == 1 ]] || collect_logs
    if [[ "${L9_E2E_KEEP_STACK:-}" == 1 ]]; then
      echo "== L9_E2E_KEEP_STACK=1: stack left up; remove it with: ${DET_COMPOSE[*]} down -v --remove-orphans =="
    else
      echo "== down -v (teardown) =="
      "${DET_COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 \
        || echo "WARN: teardown failed; run: ${DET_COMPOSE[*]} down -v --remove-orphans" >&2
    fi
  fi
  exit "$rc"
}
trap rail_teardown EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

envval() { python3 - "$1" "$2" <<'PY'
import sys
for line in open(sys.argv[1]):
    k, _, v = line.strip().partition("=")
    if k == sys.argv[2]:
        print(v.strip("'"))
PY
}

# ── 0. inputs: source revisions of all five repositories ─────────────────────
python3 - "$WORKSPACE" "$EV/source_revisions.json" <<'PY'
import json, subprocess, sys
ws, out = sys.argv[1], sys.argv[2]
repos = {"gate": "Constellation.Gate", "eie": "Enrichment.Inference.Engine",
         "ceg": "Cognitive.Engine.Graphs", "odoo": "IB-Odoo_19", "sdk": "Gate_SDK"}
res = {}
for node, d in repos.items():
    p = f"{ws}/{d}"
    head = subprocess.run(["git", "-C", p, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    br = subprocess.run(["git", "-C", p, "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", p, "status", "--porcelain", "--untracked-files=normal"],
                           capture_output=True, text=True).stdout.splitlines()
    res[node] = {"repo": d, "head": head, "branch": br, "clean": not dirty, "dirty_paths": dirty[:20]}
json.dump(res, open(out, "w"), indent=1)
print(json.dumps({k: (v["head"][:9], v["clean"]) for k, v in res.items()}))
PY

# ── 1. credentials (outside the repo; never copied into the bundle) ──────────
[[ -f "$BASE_ENV" ]] || bash "${GATE_RAIL}/scripts/gen_env.sh" "$BASE_ENV"
bash "${HERE}/gen_env_odoo.sh" "$BASE_ENV" "$ODOO_ENV"

# ── 2. clean slate + redacted topology ───────────────────────────────────────
echo "== down -v =="
"${BASE_COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
STACK_STARTED=1
"${BASE_COMPOSE[@]}" config | python3 "${HERE}/redact_odoo.py" - "$EV/compose_config.yml" "$ODOO_ENV"

# ── 3. boot (Odoo installs its addons on first start) ────────────────────────
echo "== up =="
"${BASE_COMPOSE[@]}" up -d --wait --wait-timeout 900 || true
docker ps -a --format '{{.Names}} {{.Status}}' | grep l9e2e | tee "$EV/boot_state.txt"

NEO4J_PW="$(envval "$ODOO_ENV" L9E2E_NEO4J_PASSWORD)"
# CEG refuses to boot when init_schema fails for any admitted pack, so every
# pack the mounted root serves gets its database (as the base rail does).
for spec in "${L9E2E_CEG_PACK_ROOT}"/*/spec.yaml; do
  db="$(basename "$(dirname "$spec")")"
  for _ in $(seq 1 30); do
    docker exec l9e2e-neo4j cypher-shell -u neo4j -p "$NEO4J_PW" -d system \
      "CREATE DATABASE \`${db}\` IF NOT EXISTS WAIT;" >/dev/null 2>&1 && break
    sleep 5
  done
done
docker restart l9e2e-ceg >/dev/null 2>&1 || true

# `up --wait` returns as soon as one container exits, and CEG exits on its first
# boot (its pack databases do not exist until the loop above), so the wait above
# does not cover Odoo. Odoo answers /web/health only after it has installed its
# addons: wait for that, and stop the run if it never happens. A driver phase
# started against a half-installed registry proves nothing.
await_healthy() {  # $1 = container, $2 = timeout in seconds
  local deadline=$(( $(date +%s) + $2 )) status=""
  while (( $(date +%s) < deadline )); do
    status="$(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null || true)"
    [[ "$status" == healthy ]] && { echo "$1 healthy"; return 0; }
    sleep 5
  done
  echo "FATAL: $1 is ${status:-absent}, not healthy, after ${2}s" >&2
  return 1
}
await_healthy l9e2e-odoo 900 | tee -a "$EV/boot_state.txt"
await_healthy l9e2e-ceg 300 | tee -a "$EV/boot_state.txt"

# Gate's registry read needs its admin token. It goes to curl on stdin as a
# header (-H @-), never on argv. The registry is the static rail registry Gate
# loads (GATE_NODE_REGISTRY_PATH); "healthy" is Gate's own health probe verdict.
ADMIN_TOKEN="$(envval "$ODOO_ENV" L9E2E_ADMIN_TOKEN)"
registry_get() {  # $1 = output file
  printf 'X-Admin-Token: %s\n' "$ADMIN_TOKEN" \
    | curl -sS --noproxy '*' -H @- -o "$1" http://127.0.0.1:19000/v1/registry
}
await_registry() {  # $1 = expected node count
  for i in $(seq 1 60); do
    registry_get "$EV/registry_probe.json" 2>/dev/null || true
    n="$(python3 -c 'import json,sys
try: print(sum(1 for v in json.load(open(sys.argv[1])).values() if v.get("healthy")))
except Exception: print(0)' "$EV/registry_probe.json")"
    [[ "$n" == "$1" ]] && { echo "registry: $n healthy nodes after ~$((i*5))s"; return 0; }
    sleep 5
  done
  echo "registry: expected $1 healthy nodes, have ${n:-0}"; return 1
}
await_registry "$NODES" | tee "$EV/registry_wait.txt" || true

# EIE's image entrypoint runs `alembic upgrade head` on start; re-running it
# here is an idempotent check that the schema is at head (no-op when it is).
docker exec -w /app l9e2e-eie alembic upgrade head > "$EV/eie_migrations.txt" 2>&1 \
  || echo "EIE MIGRATION FAILED (see eie_migrations.txt)"
docker exec l9e2e-eie-pg psql -U enrich -d enrich -Atc \
  "select table_name from information_schema.tables where table_schema='public' order by 1" \
  >> "$EV/eie_migrations.txt" 2>&1 || true
registry_get "$EV/registry_probe.json" || true
python3 -m json.tool "$EV/registry_probe.json" > "$EV/gate_registry.json" || true
rm -f "$EV/registry_probe.json"

# ── 4. what actually runs: image revisions, accommodations, SDK commits ──────
# The base rail's sdk_probe.py asks importlib.metadata under each image's own
# interpreter, so it finds the SDK wherever the image installed it (Gate and
# Odoo: system site-packages; EIE and CEG: /opt/venv).
python3 - "$EV/image_provenance.json" "${GATE_RAIL}/scripts/sdk_probe.py" "${IMAGES[@]}" <<'PY'
import json, subprocess, sys
probe = open(sys.argv[2]).read()
out = {}
for node in sys.argv[3:]:
    img = f"l9e2e/{node}:local"
    fmt = '{{json .Config.Labels}}'
    labels = subprocess.run(["docker", "image", "inspect", img, "--format", fmt], capture_output=True, text=True)
    interpreter = "python3" if node == "odoo" else "python"
    run = subprocess.run(["docker", "run", "--rm", "-i", "--entrypoint", interpreter, img, "-I", "-"],
                         input=probe, capture_output=True, text=True)
    try:
        sdk = json.loads(run.stdout.strip() or "{}")
    except json.JSONDecodeError:
        sdk = {"error": (run.stderr or run.stdout)[-300:]}
    du = sdk.get("direct_url") or {}
    commit = (du.get("vcs_info") or {}).get("commit_id")
    if not commit and du.get("url", "").endswith(".tar.gz"):
        commit = du["url"].rsplit("/", 1)[-1][:-7]
    out[node] = {"labels": json.loads(labels.stdout or "null"), "sdk": sdk, "sdk_commit": commit}
json.dump(out, open(sys.argv[1], "w"), indent=1)
print(json.dumps({k: {"rev": (v["labels"] or {}).get("org.opencontainers.image.revision", "")[:9],
                      "accommodation": (v["labels"] or {}).get("io.l9.e2e.accommodation"),
                      "sdk_overlay": ((v["labels"] or {}).get("io.l9.e2e.sdk_overlay") or "")[:9],
                      "sdk_adoption": (v["labels"] or {}).get("io.l9.e2e.sdk_adoption"),
                      "sdk": (v["sdk_commit"] or "")[:9]} for k, v in out.items()}, indent=1))
PY

# ── 4b. SDK participation: nodes active + routable with zero node Gate code ──
node_ready() {  # $1 container -> "<http status> <participation state>"
  docker exec "$1" python3 -c '
import json, sys, urllib.request, urllib.error
try:
    with urllib.request.urlopen("http://127.0.0.1:8000/v1/ready", timeout=4) as r:
        code, body = r.status, json.load(r)
except urllib.error.HTTPError as e:
    code, body = e.code, json.load(e)
except Exception:
    code, body = 0, {}
print(code, (body.get("gate_participation") or {}).get("state", "unknown"))
' 2>/dev/null || echo "0 unreachable"
}
SDK_CONTAINERS=(l9e2e-eie l9e2e-ceg l9e2e-sdk-node)
if [[ "$SDKP" == "1" ]]; then
  echo "== SDK participation: active + routable =="
  for c in "${SDK_CONTAINERS[@]}"; do echo "$c $(node_ready "$c")"; done > "$EV/sdk_ready_boot.txt"
  cat "$EV/sdk_ready_boot.txt"
  # Routable: the minimal node calls its own action THROUGH Gate with the SDK's
  # GateClient and env config; Gate resolves sdk-echo to the node it registered.
  docker exec l9e2e-sdk-node python3 -c '
import asyncio, json
from constellation_node_sdk import GateClient, get_gate_client_config_from_env
async def main():
    client = GateClient(get_gate_client_config_from_env())
    pkt = await client.execute(action="sdk-echo", payload={"probe": "l9e2e"}, tenant="l9e2e", timeout_ms=15000)
    print(json.dumps({"source_node": pkt.address.source_node, "signing_key_id": pkt.security.signing_key_id,
                      "payload": pkt.payload}))
asyncio.run(main())
' > "$EV/sdk_routable.txt" 2>&1 || true
  cat "$EV/sdk_routable.txt"
  python3 "${HERE}/sdk_participation_verdict.py" boot "$EV"
fi

# ── 5. Odoo scenarios, inside the real Odoo 19 registry ──────────────────────
odoo_phase() {  # $1 = phase
  local raw="$EV/flows/odoo_$1.raw.txt"
  docker exec -e L9E2E_PHASE="$1" l9e2e-odoo sh -c \
    'odoo shell -d l9e2e --db_host=odoo-db --db_port=5432 --db_user=odoo \
       --db_password="$L9E2E_ODOO_DB_PASSWORD" \
       --addons-path=/mnt/extra-addons,/usr/lib/python3/dist-packages/odoo/addons \
       --shell-interface=python --log-level=warn < /l9e2e/odoo_driver.py' \
    > "$raw.unredacted" 2>&1 || true
  python3 "${HERE}/redact_odoo.py" "$raw.unredacted" "$raw" "$ODOO_ENV"
  rm -f "$raw.unredacted"
  python3 - "$raw" "$EV/flows/odoo_$1.json" <<'PY'
import json, sys
text = open(sys.argv[1]).read()
try:
    body = text.split("L9E2E-RESULT-BEGIN", 1)[1].split("L9E2E-RESULT-END", 1)[0]
    data = json.loads(body)
except (IndexError, json.JSONDecodeError):
    data = {"driver_error": "no result block", "tail": text[-2000:]}
json.dump(data, open(sys.argv[2], "w"), indent=1)
for k, v in (data.get("checks") or {}).items():
    print(f"  {k}: {v.get('status')}")
if data.get("driver_error"):
    print("  DRIVER ERROR:", str(data["driver_error"])[-400:])
PY
}

echo "== odoo: configure ==";   odoo_phase configure
echo "== odoo: transport (EIE staging, live provider) =="; odoo_phase transport
echo "== odoo: match (Odoo -> Gate -> CEG) =="; odoo_phase match
echo "== odoo: adversarial ==";  odoo_phase adversarial
if [[ "$SDKP" == "1" ]]; then
  echo "== odoo: consumer_sdk (activate + typed refusals) =="; odoo_phase consumer_sdk
fi

echo "== EIE -> deterministic source (business path) =="
"${DET_COMPOSE[@]}" up -d --wait --wait-timeout 300 enrichment-engine || true
await_registry "$NODES" | tee "$EV/registry_wait_business.txt" || true
docker exec l9e2e-eie sh -c 'echo "L9_ENVIRONMENT=$L9_ENVIRONMENT L9_ENRICHMENT_PROVIDER=$L9_ENRICHMENT_PROVIDER"' \
  > "$EV/eie_business_profile.txt" 2>&1 || true
echo "== odoo: business ==";     odoo_phase business

# ── 5b. Gate restart: Gate's registry is in memory; every node must
#        re-register on its own. Default mode: the nodes' own loops (EIE, CEG).
#        SDK mode: Gate is DOWN long enough for a re-registration to fail, so
#        readiness must drop (503, degraded) and come back (200, active) when
#        Gate returns, driven by Gate_SDK alone.
if [[ "$SDKP" == "1" ]]; then
  echo "== Gate outage + recovery (SDK participation) =="
  docker stop l9e2e-gate >/dev/null
  t0=$(date +%s)
  for _ in $(seq 1 45); do
    states="$(for c in "${SDK_CONTAINERS[@]}"; do node_ready "$c"; done | awk '{print $1}' | sort -u | tr '\n' ' ')"
    [[ "$states" == "503 " ]] && { echo "$(( $(date +%s) - t0 ))" > "$EV/sdk_degraded_after_s.txt"; break; }
    sleep 2
  done
  for c in "${SDK_CONTAINERS[@]}"; do echo "$c $(node_ready "$c")"; done > "$EV/sdk_ready_outage.txt"
  cat "$EV/sdk_ready_outage.txt"
  docker start l9e2e-gate >/dev/null
else
  docker restart l9e2e-gate >/dev/null
fi
L9E2E_ADMIN_TOKEN="$ADMIN_TOKEN" python3 "${HERE}/sdk_participation_verdict.py" registry "$EV" "$NODES"
if [[ "$SDKP" == "1" ]]; then
  for _ in $(seq 1 30); do
    states="$(for c in "${SDK_CONTAINERS[@]}"; do node_ready "$c"; done | awk '{print $1}' | sort -u | tr '\n' ' ')"
    [[ "$states" == "200 " ]] && break
    sleep 2
  done
  for c in "${SDK_CONTAINERS[@]}"; do echo "$c $(node_ready "$c")"; done > "$EV/sdk_ready_recovered.txt"
  cat "$EV/sdk_ready_recovered.txt"
  python3 "${HERE}/sdk_participation_verdict.py" recovery "$EV"
fi
echo "== odoo: match after Gate restart =="; odoo_phase match

# ── 6. structural isolation, asserted against Docker itself ─────────────────
python3 - "$EV/flows/isolation.json" <<'PY'
import json, subprocess, sys
def probe(c, h):
    r = subprocess.run(["docker", "exec", c, "getent", "hosts", h], capture_output=True, text=True)
    return {"container": c, "host": h, "exit_code": r.returncode}
res = {
    "odoo_to_eie_must_fail": probe("l9e2e-odoo", "enrichment-engine"),
    "odoo_to_ceg_must_fail": probe("l9e2e-odoo", "graph"),
    "odoo_to_gate_must_work": probe("l9e2e-odoo", "gate"),
    "eie_to_odoo_must_fail": probe("l9e2e-eie", "odoo"),
}
ok = (res["odoo_to_eie_must_fail"]["exit_code"] != 0 and res["odoo_to_ceg_must_fail"]["exit_code"] != 0
      and res["odoo_to_gate_must_work"]["exit_code"] == 0 and res["eie_to_odoo_must_fail"]["exit_code"] != 0)
res["verdict"] = "PASS" if ok else "FAIL"
json.dump(res, open(sys.argv[1], "w"), indent=1)
print("isolation:", res["verdict"])
PY

# ── 7. logs (redacted) + state ───────────────────────────────────────────────
collect_logs

# ── 8. verdict ───────────────────────────────────────────────────────────────
python3 "${HERE}/redact_odoo.py" --scan "$EV" "$ODOO_ENV" > "$EV/secret_scan.json" || true
cat "$EV/secret_scan.json"
# `set -e` + pipefail would abort on a FAIL verdict before the bundle path is
# printed; capture the verdict's status explicitly instead.
status=0
python3 "${HERE}/assert_odoo_evidence.py" "$EV" > "$EV/assertions.txt" || status=$?
cat "$EV/assertions.txt"
echo "evidence bundle: $EV"
exit "$status"
