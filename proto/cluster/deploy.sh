#!/usr/bin/env bash
# Deploy the static prototype to the LAN server: http://gsv.local:8800/hunt-lab/cluster-proto/
# No build step. The shared modules (proto/shared, linked here as ./shared) are copied in, so the deployed
# page is a self-contained snapshot and keeps working if the shared directory moves on.
set -euo pipefail
cd "$(dirname "$0")"
OUT=~/.agent/hunt-lab/cluster-proto
mkdir -p "$OUT"
rsync -aL --delete --exclude '*.mjs' --exclude '*.py' --exclude '*.sh' --exclude '*.md' --exclude node_modules --exclude measurements.json ./ "$OUT/"
chmod -R a+rX "$OUT"
echo "deployed to $OUT  ->  http://gsv.local:8800/hunt-lab/cluster-proto/"
