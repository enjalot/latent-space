"""Shells for a text world: runs pipeline/world3d/build_shapes.py and build_hull.py UNCHANGED against the text-worlds root
(their source is read and executed with ROOT pointing at /data2/hunt-lab/text/worlds, so nothing under pipeline/world3d or
/data2/hunt-lab/cluster is touched). Output: /data2/hunt-lab/text/worlds/proto-aux/shapes/<bundle>/ (shapes, wrap, hull, wrap2),
then gzip copies beside the files the prototype fetches through fetchGz.

  python shells.py <bundle> [<bundle> ...]
"""
import gzip, sys
from pathlib import Path

PROTO = Path(__file__).resolve().parents[2] / 'pipeline' / 'world3d'; ROOT = '/data2/hunt-lab/text/worlds'
for script in ('build_shapes.py', 'build_hull.py'):
    src = (PROTO / script).read_text(); old = "ROOT = Path('/data2/hunt-lab/cluster')"; assert src.count(old) == 1, script
    exec(compile(src.replace(old, f"ROOT = Path('{ROOT}')"), str(PROTO / script), 'exec'), {'__name__': '__main__'})
for b in sys.argv[1:]:
    d = Path(ROOT) / 'proto-aux' / 'shapes' / b
    for f in ('shapes.json', 'shapes.bin', 'wrap2.json', 'wrap2.bin'):
        (d / (f + '.gz')).write_bytes(gzip.compress((d / f).read_bytes(), 6))
    print(b, {f.name: f.stat().st_size for f in sorted(d.iterdir())})
