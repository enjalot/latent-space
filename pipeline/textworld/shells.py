"""Shells for a text world: runs pipeline/world3d/build_shapes.py and build_hull.py UNCHANGED against the text-worlds root
(their source is read and executed with the one line that starts `ROOT = ` replaced (up to its first `;`) by the text-worlds root, `worlds` in
configs/text.toml, so nothing under pipeline/world3d or the picture worlds' data is touched).
Output: <worlds>/proto-aux/shapes/<bundle>/ (shapes, wrap, hull, wrap2),
then gzip copies beside the files the prototype fetches through fetchGz.

  python shells.py <bundle> [<bundle> ...]
"""
import gzip, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

PROTO = Path(__file__).resolve().parents[2] / 'pipeline' / 'world3d'; ROOT = str(S.worlds)
for script in ('build_shapes.py', 'build_hull.py'):
    src = (PROTO / script).read_text(); old = re.compile(r"^ROOT = [^;\n]+", re.M); assert len(old.findall(src)) == 1, script
    exec(compile(old.sub(lambda m: f"ROOT = Path({ROOT!r})", src), str(PROTO / script), 'exec'), {'__name__': '__main__', '__file__': str(PROTO / script)})
for b in sys.argv[1:]:
    d = Path(ROOT) / 'proto-aux' / 'shapes' / b
    for f in ('shapes.json', 'shapes.bin', 'wrap2.json', 'wrap2.bin'):
        (d / (f + '.gz')).write_bytes(gzip.compress((d / f).read_bytes(), 6))
    print(b, {f.name: f.stat().st_size for f in sorted(d.iterdir())})
