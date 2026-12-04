#!/usr/bin/env bash
# --- L9_META ---
# l9_schema: 1
# origin: engine-specific
# engine: graph
# layer: [docs]
# tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, evidence]
# owner: engine-team
# status: active
# --- /L9_META ---
# Arm ii tool: l9-topology read-only queries on the S2 compiled packet (sha256:b8162bac...).
# Usage: arm-topology {impact|query-claims|inspect-packet} [args...]   (--input-bundle is supplied)
set -euo pipefail
case "${1:-}" in impact|query-claims|inspect-packet) ;; *) echo "allowed: impact | query-claims | inspect-packet" >&2; exit 2;; esac
cmd=$1; shift
cd /home/user/s4work/tools/topology
exec /home/user/s4work/uvenv/bin/uv run --locked -q l9-topology "$cmd" --input-bundle /home/user/s4work/topo "$@"
