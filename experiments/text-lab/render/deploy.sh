#!/usr/bin/env bash
# Copy the static pages to the LAN server: http://gsv.local:8800/hunt-lab/text-lab/render/
# Symlinks (vendor = three.js, gallery.css, atlas, data, fonts) are followed, so the served folder is self-contained.
# atlas, data and fonts are made by link-data.sh (TEXT_RENDER_DATA) if they are not there yet.
set -euo pipefail
cd "$(dirname "$0")"
OUT=~/.agent/hunt-lab/text-lab/render
[ -e atlas ] && [ -e data ] && [ -e fonts ] || bash link-data.sh
mkdir -p "$OUT"
rsync -aL --delete --exclude tools --exclude deploy.sh --exclude link-data.sh --exclude node_modules --exclude '*.webp' ./ "$OUT/"
chmod -R a+rX "$OUT"
echo "deployed to $OUT"
