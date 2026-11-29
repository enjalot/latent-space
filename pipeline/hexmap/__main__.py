"""python -m hexmap <step>[,<step>...] --config map.toml [--target base|update] [--force]

Steps: prep, map, layout, stores, names, bundle, bake, info, verify, score, or `all` (map .. verify).
Each step skips what is already done unless --force (which only re-writes the bundle)."""
from __future__ import annotations

import argparse
import json
import time

from . import config as C
from .hexlib import log
from .steps import ALL, ALL_TEXT, STEPS


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m hexmap', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('steps'); ap.add_argument('--config', required=True); ap.add_argument('--target', default='base', choices=['base', 'update'])
    ap.add_argument('--force', action='store_true', help='re-write the bundle even if it exists')
    a = ap.parse_args(argv); cfg = C.load(a.config); cfg.raw['_force'] = a.force
    steps = list(ALL_TEXT if cfg.map.get('kind') == 'text' else ALL) if a.steps == 'all' else a.steps.split(',')
    for s in steps:
        if s not in STEPS:
            raise SystemExit(f'unknown step {s!r}; steps: {", ".join(STEPS)}')
    timing = {}
    for s in steps:
        t = time.monotonic(); log(f'== {s} ({a.target})'); STEPS[s](cfg, a.target); timing[s] = round(time.monotonic() - t, 1)
    log('done', json.dumps(timing))


if __name__ == '__main__':
    main()
