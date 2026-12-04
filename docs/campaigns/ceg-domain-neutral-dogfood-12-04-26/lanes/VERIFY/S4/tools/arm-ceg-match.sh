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
cd /home/user/s4work/runtime && PYTHONPATH=/home/user/s4work/runtime exec uv run --locked -q python /home/user/s4work/bin/arm_ceg_match.py "$@" 2>/dev/null
