#!/usr/bin/env bash
# Deploy the text-worlds prototype to its OWN folder on the LAN server: http://gsv.local:8800/hunt-lab/text-proto/
# Writes only ~/.agent/hunt-lab/text-proto/. Never the live picture prototype (cluster-proto).
# No build step. Linked folders (proto/shared, the render track's text library, the pack track's loader, the ship
# model) are copied in, so the deployed page is a self-contained snapshot.
set -euo pipefail
cd "$(dirname "$0")"
OUT=~/.agent/hunt-lab/text-proto
case "$OUT" in */hunt-lab/text-proto) ;; *) echo "refusing: $OUT is not the text prototype's folder"; exit 1;; esac
mkdir -p "$OUT"
rsync -aL --delete --exclude '*.mjs' --exclude '*.cjs' --exclude '*.py' --exclude '*.sh' --exclude '*.md' --exclude node_modules --exclude 'jobs' ./ "$OUT/"
# every deploy gets its own script directory, so a browser (phones especially) can never mix old cached modules with new ones
STAMP=$(date +%Y%m%d%H%M%S); mkdir -p "$OUT/v/$STAMP"; cp "$OUT"/*.js "$OUT/v/$STAMP/"; cp -r "$OUT/assets" "$OUT/textlib" "$OUT/shared" "$OUT/v/$STAMP/"
sed -i -E "s#\"\./shared/#\"./v/$STAMP/shared/#g; s#src=\"\./([a-z]+\.js)\"#src=\"./v/$STAMP/\1\"#; s#href=\"\./([a-z]+)\.css\"#href=\"./\1.css?v=$STAMP\"#" "$OUT"/*.html
# keep the three newest script directories
ls -1d "$OUT"/v/* | sort | head -n -3 | xargs -r rm -rf
chmod -R a+rX "$OUT"
echo "deployed to $OUT  ->  http://gsv.local:8800/hunt-lab/text-proto/"
