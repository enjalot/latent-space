#!/usr/bin/env bash
# Put the built site (deploy/build-pages.sh) on the gh-pages branch as one fresh commit.
#   deploy/publish-pages.sh           # dry run: makes the commit in a scratch repo and shows what would be pushed
#   deploy/publish-pages.sh --push    # force-pushes it to origin gh-pages (the branch only ever holds the latest build)
# GitHub Pages must be set to serve the gh-pages branch (repo Settings > Pages); the site is public even if the repo is private.
set -euo pipefail
cd "$(dirname "$0")/.."
DIST=${DIST:-/data2/hunt-lab/pages-dist}; REMOTE=$(git remote get-url origin); REV=$(git rev-parse --short HEAD)
[ -f "$DIST/index.html" ] || { echo "no build at $DIST; run deploy/build-pages.sh first"; exit 1; }
TMP=$(mktemp -d /data2/hunt-lab/cache/gh-pages.XXXXXX); trap 'rm -rf "$TMP"' EXIT
cp -a "$DIST/." "$TMP/"; cd "$TMP"
git init -q -b gh-pages; git add -A; git commit -q -m "Site build from $REV ($(grep -o "release [0-9a-z]*" v/*/config.js | head -1))"
echo "$(git ls-files | wc -l) files, $(du -sh --exclude=.git . | cut -f1) -> $REMOTE gh-pages"
if [ "${1:-}" = --push ]; then git push -f "$REMOTE" gh-pages; else echo "dry run; add --push to publish"; fi
