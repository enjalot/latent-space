#!/usr/bin/env bash
# Copy the static pages to the LAN server: http://gsv.local:8800/hunt-lab/render-gallery/
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=~/.agent/hunt-lab/render-gallery
mkdir -p "$OUT"
rsync -a --delete --exclude node_modules --exclude '*.mjs' --exclude package*.json ../visualizer/world3d/shared "$OUT/"
rsync -a --delete --exclude node_modules --exclude '*.mjs' --exclude package*.json --exclude gallery render-lab "$OUT/"
[ -d render-lab/gallery ] && rsync -a render-lab/gallery/ "$OUT/"
echo "deployed to $OUT"
