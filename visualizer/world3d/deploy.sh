#!/usr/bin/env bash
# Deploy the static prototype to the LAN server: http://gsv.local:8800/hunt-lab/cluster-proto/
# No build step. The shared modules (./shared) are copied in with the page, so the deployed
# page is a self-contained snapshot.
set -euo pipefail
cd "$(dirname "$0")"
OUT=~/.agent/hunt-lab/cluster-proto
mkdir -p "$OUT"
# --filter P: the redirect stubs experiments/explainers/deploy.sh leaves here for the pages that moved out are kept
rsync -aL --delete --filter 'P /*.html' --exclude tools --exclude '*.mjs' --exclude '*.py' --exclude '*.sh' --exclude '*.md' --exclude node_modules --exclude measurements.json ./ "$OUT/"
# every deploy gets its own script directory, so a browser (phones especially) can never mix old cached modules with new ones
STAMP=$(date +%Y%m%d%H%M%S); mkdir -p "$OUT/v/$STAMP"; cp "$OUT"/*.js "$OUT/v/$STAMP/"; [ -d "$OUT/assets" ] && cp -r "$OUT/assets" "$OUT/v/$STAMP/assets"; cp -r "$OUT/shared" "$OUT/v/$STAMP/shared"
sed -i -E "s#\"\./shared/#\"./v/$STAMP/shared/#g; s#src=\"\./([a-z]+\.js)\"#src=\"./v/$STAMP/\1\"#; s#href=\"\./([a-z]+)\.css\"#href=\"./\1.css?v=$STAMP\"#" "$OUT"/*.html
chmod -R a+rX "$OUT"
echo "deployed to $OUT  ->  http://gsv.local:8800/hunt-lab/cluster-proto/"
