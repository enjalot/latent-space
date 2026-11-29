#!/usr/bin/env bash
# Desktop bundle (hunt tiles plan, step 6): Electron (@electron/packager) around the tiles prototype's desktop tier, with the
# world on disk. Assets are hard links into /data2/hunt-lab/cluster (same filesystem: no second copy on disk).
#   bash build-bundle.sh [linux-x64|darwin-arm64 ...]       output: /data2/hunt-lab/bundle/out/
# Left out on purpose (fetched from the LAN server at the same path when a cluster is opened, as in every tier):
#   the 256 px thumbnail store (773 GB), and the interior picture atlases + refs (MONET leaf pictures), see BUNDLE_INTERIORS.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); B=/data2/hunt-lab/bundle; W=world-monet-v1-leaf16-tiles; C=/data2/hunt-lab/cluster; A=$C/proto-aux
source ~/.nvm/nvm.sh >/dev/null
export ELECTRON_CACHE=/data2/cache/electron electron_config_cache=/data2/cache/electron npm_config_cache=/data2/cache/npm
# 1. the renderer, as deployed for the desktop tier
bash "$HERE/../../visualizer/world3d/deploy-tiles.sh" desktop $W
# 2. the site tree the hunt:// scheme serves
S=$B/site; rm -rf "$S"; mkdir -p "$S/hunt-lab/data/cluster/proto-aux"
cp -r ~/.agent/hunt-lab/tiles-proto-desktop "$S/hunt-lab/tiles-proto-desktop"
mkdir -p "$S/hunt-lab/data/cluster/$W"
for f in top.json top.json.gz top-atlas.webp clusters mosaic; do cp -rLl "$C/$W/$f" "$S/hunt-lab/data/cluster/$W/"; done
[ "${BUNDLE_INTERIORS:-0}" = 1 ] && cp -rLl "$C/$W/atlas" "$S/hunt-lab/data/cluster/$W/" && mkdir -p "$S/hunt-lab/data/cluster/proto-aux/$W" && cp -rLl "$A/$W/refs" "$S/hunt-lab/data/cluster/proto-aux/$W/"
for k in shapes names map members; do [ -e "$A/$k/$W" ] && mkdir -p "$S/hunt-lab/data/cluster/proto-aux/$k" && cp -rLl "$A/$k/$W" "$S/hunt-lab/data/cluster/proto-aux/$k/"; done
mkdir -p "$S/hunt-lab/data/cluster/proto-aux/tiles/$W" && cp -rLl "$A/tiles/$W/desktop" "$S/hunt-lab/data/cluster/proto-aux/tiles/$W/"
# 3. the app, per platform; the site goes beside it in resources/ (hard links again)
mkdir -p $B/build $B/out; cp "$HERE/package.json" "$HERE/main.js" $B/build/
cd $B/build; [ -d node_modules/electron/dist ] || { npm install --no-audit --no-fund; node node_modules/electron/install.js; }
for plat in "${@:-linux-x64}"; do
  npx @electron/packager . hunt-desktop --platform=${plat%-*} --arch=${plat#*-} --out=$B/out --overwrite --asar --ignore='^/site' --quiet
  R=$B/out/hunt-desktop-$plat; [ "${plat%-*}" = darwin ] && R="$R/hunt-desktop.app/Contents/Resources" || R="$R/resources"
  rm -rf "$R/site"; cp -rl "$S" "$R/site"
  echo "$plat: app $(du -sh --exclude=site $B/out/hunt-desktop-$plat | cut -f1), assets $(du -sh "$R/site" | cut -f1)"
done
