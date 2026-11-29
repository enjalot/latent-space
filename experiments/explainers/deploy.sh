#!/usr/bin/env bash
# Deploy the explanation pages to the LAN server: http://gsv.local:8800/hunt-lab/explainers/
# No build step. The pages import the 3D viewer's modules (world.js, top.js, spacing.js, ship.js, shared/) through their
# import maps; those are copied in from ../../visualizer/world3d/, so the deployed pages are a self-contained snapshot.
# Scripts go into v/<stamp>/ so a browser never mixes cached old modules with new ones; the last 3 stamps are kept.
# The pages used to live in cluster-proto/: a redirect stub per page is left there (the viewer's deploy keeps them).
set -euo pipefail
cd "$(dirname "$0")"
OUT=~/.agent/hunt-lab/explainers; OLD=~/.agent/hunt-lab/cluster-proto
STAMP=$(date +%Y%m%d%H%M%S); V="$OUT/v/$STAMP"
mkdir -p "$V/world3d"
rsync -aL --exclude '*.html' --exclude '*.md' --exclude '*.sh' --exclude '*.py' --exclude tools --exclude node_modules \
  ../../visualizer/world3d/ "$V/world3d/"
cp ./*.js ./*.css "$V/"
cp ./*.html "$OUT/"
sed -i -E "s#href=\"\.\./\.\./visualizer/world3d/\"#href=\"../cluster-proto/\"#g; s#\.\./\.\./visualizer/world3d/#./v/$STAMP/world3d/#g; s#src=\"\./([a-z0-9]+\.js)\"#src=\"./v/$STAMP/\1\"#; s#href=\"\./([a-z]+)\.css\"#href=\"./v/$STAMP/\1.css\"#g" "$OUT"/*.html
ls -1d "$OUT"/v/*/ | sort | head -n -3 | xargs -r rm -rf
# redirect stubs at the old addresses (keep the hash: the pages read their options from it)
mkdir -p "$OLD"
for f in *.html; do
  printf '<!doctype html><meta charset="utf-8"><title>moved</title><meta http-equiv="refresh" content="0; url=../explainers/%s">\n<script>location.replace("../explainers/%s" + location.search + location.hash)</script>\n<p>Moved to <a href="../explainers/%s">../explainers/%s</a>.</p>\n' "$f" "$f" "$f" "$f" > "$OLD/$f"
done
chmod -R a+rX "$OUT" "$OLD"
echo "deployed to $OUT  ->  http://gsv.local:8800/hunt-lab/explainers/ (stubs in $OLD)"
