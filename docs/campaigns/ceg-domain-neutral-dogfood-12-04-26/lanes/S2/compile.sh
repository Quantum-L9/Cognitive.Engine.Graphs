#!/usr/bin/env bash
# --- L9_META ---
# l9_schema: 1
# origin: engine-specific
# engine: graph
# layer: [docs]
# tags: [campaign, ceg-domain-neutral-dogfood, evidence, s2c]
# owner: engine-team
# status: active
# --- /L9_META ---
# Lane S2c — read-only Meta/Topology compile of the CEG snapshot subject.
# Exact command record for COMPILE-RECEIPT.md. One invocation = one run.
#
# Usage: compile.sh <run-dir> <uv-0.13.8-binary>
#   <run-dir>/src/{ceg,gate,eie,topology,meta}  pristine subject checkouts at the
#       pinned SHAs (git init + fetch --depth 1 <sha>); no ignored files allowed.
#   <run-dir>/tools/{meta,topology}  separate tool checkouts at the same SHAs,
#       prepared with `npm ci` and `uv sync --locked`.
# Every output lands under <run-dir>; no repository working tree is written.
set -euo pipefail
R=$1
UV=$2
declare -A NAME=(
  [ceg]=Quantum-L9/Cognitive.Engine.Graphs
  [gate]=Quantum-L9/Constellation.Gate
  [eie]=Quantum-L9/Enrichment.Inference.Engine
  [topology]=Quantum-L9/l9-constellation-topology
  [meta]=Quantum-L9/l9-meta-injector
)
ORDER=(ceg gate eie topology meta)

# Subjects must be pristine: the producer's paths-omitted diagnostic counts
# ignored files, so they would change the packet semantic_hash (finding F2).
for k in "${ORDER[@]}"; do
  if [ -n "$(git -C "$R/src/$k" status --porcelain --ignored)" ]; then
    echo "subject $k is not pristine" >&2
    exit 3
  fi
done

mkdir -p "$R/rmp"
for k in "${ORDER[@]}"; do
  sha=$(git -C "$R/src/$k" rev-parse HEAD)
  (cd "$R/tools/meta" && npm run --silent repository-model -- "$R/src/$k" \
    --name "${NAME[$k]}" --revision "git:$sha" --out "$R/rmp/$k") >"$R/rmp-$k.log"
done

args=()
for k in "${ORDER[@]}"; do args+=(--input-bundle "$R/rmp/$k"); done
(cd "$R/tools/topology" && "$UV" run --locked l9-topology compile-packet \
  --repo-root . "${args[@]}" --out "$R/topo") >"$R/compile.json" 2>"$R/compile.err"

(cd "$R/topo" && find . -type f -print0 | sort -z | xargs -0 sha256sum) >"$R/topo.SHA256SUMS"
mv "$R/topo.SHA256SUMS" "$R/topo/SHA256SUMS"

for k in "${ORDER[@]}"; do
  if [ -n "$(git -C "$R/src/$k" status --porcelain --ignored)" ]; then
    echo "subject $k was modified by the compile" >&2
    exit 4
  fi
done
