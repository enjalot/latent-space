#!/usr/bin/env bash
# Deploy the tiles build (branch tiles-20261122) to its own folders beside the live prototype, one per tier:
#   ~/.agent/hunt-lab/tiles-proto-<tier>/  ->  http://gsv.local:8800/hunt-lab/tiles-proto-<tier>/
# Never writes ~/.agent/hunt-lab/cluster-proto/. Each folder sets window.TILES_TIER and a default world.
#   bash deploy-tiles.sh <tier> <default world> [folder]     (folder default tiles-proto-<tier>, e.g. tiles-proto-e3-web)
set -euo pipefail
cd "$(dirname "$0")"
TIER=$1; WORLD=$2; FOLDER=${3:-tiles-proto-$TIER}; OUT=~/.agent/hunt-lab/$FOLDER
case "$OUT" in */cluster-proto*) echo "refusing to deploy over the live prototype"; exit 1;; esac
mkdir -p "$OUT"
rsync -aL --delete --exclude '*.mjs' --exclude '*.py' --exclude '*.sh' --exclude '*.md' --exclude '*.cjs' --exclude node_modules --exclude measurements.json ./ "$OUT/"
STAMP=$(date +%Y%m%d%H%M%S); mkdir -p "$OUT/v/$STAMP"; cp "$OUT"/*.js "$OUT/v/$STAMP/"; [ -d "$OUT/assets" ] && cp -r "$OUT/assets" "$OUT/v/$STAMP/assets"; cp -r "$OUT/shared" "$OUT/v/$STAMP/shared"
sed -i -E "s#\"\./shared/#\"./v/$STAMP/shared/#g; s#src=\"\./([a-z]+\.js)\"#src=\"./v/$STAMP/\1\"#; s#href=\"\./([a-z]+)\.css\"#href=\"./\1.css?v=$STAMP\"#" "$OUT"/*.html
# the tier and its default world, before any module runs
sed -i "0,/<script type=\"importmap\">/s##<script>window.TILES_TIER='$TIER'; if (!location.hash) history.replaceState(null, '', '\#world=$WORLD');</script>\n<script type=\"importmap\">#" "$OUT/index.html"
chmod -R a+rX "$OUT"
echo "deployed $TIER to $OUT  ->  http://gsv.local:8800/hunt-lab/$FOLDER/"
