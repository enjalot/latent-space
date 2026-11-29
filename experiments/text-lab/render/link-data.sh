#!/usr/bin/env bash
# Setup step for the render lab pages: link the data folders they read (./atlas, ./data, ./fonts; not in git).
#   TEXT_RENDER_DATA=<folder> bash link-data.sh
# The folder is the render track's output (README there): atlas/, pagedata/, pagefonts/. Default: this machine's
# copy: the 3D settings' data root (configs/world3d.toml `data`, or WORLD3D_DATA) + /text/render.
set -euo pipefail
cd "$(dirname "$0")"
SRC=${TEXT_RENDER_DATA:-$(python3 ../../../pipeline/settings.py world3d get data)/text/render}
[ -d "$SRC" ] || { echo "no render data at $SRC (set TEXT_RENDER_DATA)"; exit 1; }
for pair in atlas:atlas data:pagedata fonts:pagefonts; do
  ln -sfn "$SRC/${pair#*:}" "${pair%%:*}"
done
echo "linked atlas, data, fonts -> $SRC"
