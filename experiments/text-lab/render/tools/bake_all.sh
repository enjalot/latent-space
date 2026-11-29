#!/usr/bin/env bash
# Bake every atlas the pages use (about 5 seconds). Needs charset.json from coverage.py.
set -euo pipefail
cd "$(dirname "$0")"; P=/data2/hunt-lab/text/render/venv/bin/python; F=/data2/hunt-lab/text/render/fonts; I=$F/inter/extras/ttf
$P bake_atlas.py inter-regular $I/Inter-Regular.ttf --name "Inter Regular"
$P bake_atlas.py inter-medium $I/Inter-Medium.ttf --name "Inter Medium" --fallback-weight Medium
$P bake_atlas.py inter-semibold $I/Inter-SemiBold.ttf --name "Inter SemiBold" --fallback-weight Medium
$P bake_atlas.py plexcond-regular $F/IBMPlexSansCondensed-Regular.ttf --name "IBM Plex Sans Condensed Regular"
$P bake_atlas.py plexcond-medium $F/IBMPlexSansCondensed-Medium.ttf --name "IBM Plex Sans Condensed Medium" --fallback-weight Medium
$P bake_atlas.py plexcond-semibold $F/IBMPlexSansCondensed-SemiBold.ttf --name "IBM Plex Sans Condensed SemiBold" --fallback-weight Medium
$P bake_atlas.py overpass-regular $F/Overpass-Regular.ttf --name "Overpass Regular"
$P bake_atlas.py overpass-semibold $F/Overpass-SemiBold.ttf --name "Overpass SemiBold" --fallback-weight Medium
$P bake_atlas.py atkinson-regular $F/AtkinsonHyperlegibleNext-Regular.ttf --name "Atkinson Hyperlegible Next Regular"
$P bake_atlas.py atkinson-medium $F/AtkinsonHyperlegibleNext-Medium.ttf --name "Atkinson Hyperlegible Next Medium" --fallback-weight Medium
$P bake_atlas.py inter-regular-24 $I/Inter-Regular.ttf --name "Inter Regular, 24 px per em" --size 24 --range 6
$P bake_atlas.py inter-regular-64 $I/Inter-Regular.ttf --name "Inter Regular, 64 px per em" --size 64 --range 12
$P bake_atlas.py inter-regular-sdf $I/Inter-Regular.ttf --name "Inter Regular, single channel" --type sdf
$P bake_atlas.py inter-regular-ascii $I/Inter-Regular.ttf --name "Inter Regular, ASCII only" --ascii
$P bake_atlas.py icons-placeholder $F/NotoSansSymbols2-Regular.ttf --name "Placeholder icons (Noto Sans Symbols 2)" --size 56 --range 10 --chars 2600,2601,2602,2604,2605,260E,2618,2620,2622,2623,262F,2638,2654,265E,2660,2663,2665,2666,266B,2692,2693,2694,2695,2696,2697,2698,2699,269B,26A1,26BD,26F0,26F5,2708,2709,270E,2744,2764,1F30D,1F5A5,1F687,1F691,1F56E,1F4D6,1F52C,1F52D,1F3DB,1F9EC,1F9EA,1F4CA,1F4C8,1F5FA,1F3AD,1F3B5,1F9E0,2702,231A,2328,23F0,1F5A9,1F5A8,1F58B,1F512,1F511,1F4A1
