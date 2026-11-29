#!/bin/bash
# The Wikipedia comparison subtree, start to scores. Waits for the worlds track's READY file.
# Arms: B0T, B1, B2, B3, B2q7, B3mix and the stability reruns (B2t, B2b8, B4 were OpenAlex-only: they did not move the score there).
cd "$(dirname "$0")"; eval "$(python3 ../settings.py text env)"   # TEXT_PYTHON, TEXT_NAMING, TEXT_WORLDS: environment, else configs/text.toml
V=$TEXT_PYTHON; D=wikipedia; R=$TEXT_NAMING/$D/runs/sub12
until [ -f $TEXT_WORLDS/$D/hierarchy/READY ]; do sleep 20; done
$V prep.py --dataset $D --run sub12 || exit 1
$V ceiling.py --dataset $D --run sub12
$V arms.py --dataset $D --run sub12 --arm B0T
( for a in B2q7 B2q7s2; do $V arms.py --dataset $D --run sub12 --arm $a --parallel 4; done ) &
for a in B2 B1 B3 B2s2; do $V arms.py --dataset $D --run sub12 --arm $a --parallel 10; done
wait
$V arms.py --dataset $D --run sub12 --arm B3mix --parallel 10
for a in B0T B1 B2 B3 B2q7 B3mix; do $V judge.py --dataset $D --run sub12 --arm $a --parallel 12; done
for a in B1 B3; do $V judge.py --dataset $D --run sub12 --arm $a --field long --parallel 12; done
$V score.py --dataset $D --run sub12
