#!/usr/bin/env bash
# Static build of the hexagon map page for a public host (GitHub Pages beside the 3D page), data on R2.
# Needs viewer-config.patch applied to proto/hexmap first (it adds proto/hexmap/config.js). Touches nothing remote.
#   RELEASE=hexmap-20261129a OUT=/data2/hunt-lab/pages-dist/hexmap deploy/hexmap/build-pages.sh
#   TEST_DATA=http://127.0.0.1:8800/hunt-lab/data/hexmap/ ...   (LAN data, R2 MONET thumbnails: checks the public code path)
set -euo pipefail
cd "$(dirname "$0")/../.."
SRC=proto/hexmap
[ -f "$SRC/config.js" ] || { echo "proto/hexmap/config.js missing: apply deploy/hexmap/viewer-config.patch first" >&2; exit 1; }
RELEASE=${RELEASE:-hexmap-20261129a}
OUT=${OUT:-/data2/hunt-lab/pages-dist/hexmap}
R2=https://assets.latent.download
DATA=${TEST_DATA:-$R2/hunt/$RELEASE/hexmap/}
HEXDATA=${TEST_DATA:-$R2/hunt/$RELEASE/hexmap/}
rm -rf "$OUT"; mkdir -p "$OUT"
cp "$SRC"/*.js "$SRC"/index.html "$SRC"/style.css "$OUT"/
rm -f "$OUT"/shots.mjs
cat > "$OUT/config.js" <<EOF
/** public build (deploy/hexmap/build-pages.sh, release $RELEASE) */
export const DATA_ROOT = '$DATA';
export const STORE_PREFIXES = [
  ['/hunt-lab/data/monet-thumbs128/', '$R2/monet/thumbs/full-128-20260908a/shards/'],
  ['/hunt-lab/data/hexmap/', '$HEXDATA'],
];
export const DEFAULTS = ['monet104-leaf-surgery', 'monet104-leaf-base'];
export const TRY_GZ = true;
export function resolveData(u, base) {
  if (!/^(\\/|[a-z][a-z0-9+.-]*:)/i.test(u)) return base + u;
  for (const [a, b] of STORE_PREFIXES) if (u.startsWith(a)) return b + u.slice(a.length);
  return u;
}
EOF
STAMP=$(date +%Y%m%d%H%M%S)
sed -i -E "s#href=\"\./style\.css\"#href=\"./style.css?v=$STAMP\"#" "$OUT/index.html"
echo "built $OUT (data $DATA)"
