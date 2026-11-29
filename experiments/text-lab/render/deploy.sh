#!/usr/bin/env bash
# Copy the static pages to the LAN server: http://gsv.local:8800/hunt-lab/text-lab/render/
# Symlinks (vendor = three.js, gallery.css, atlas, data, fonts) are followed, so the served folder is self-contained.
set -euo pipefail
cd "$(dirname "$0")"
OUT=~/.agent/hunt-lab/text-lab/render
mkdir -p "$OUT"
rsync -aL --delete --exclude tools --exclude deploy.sh --exclude node_modules --exclude '*.webp' ./ "$OUT/"
chmod -R a+rX "$OUT"
echo "deployed to $OUT"
