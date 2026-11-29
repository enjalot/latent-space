"""Machine settings of the 3D pipelines (pipeline/cluster, world3d, naming, scale, render, search).

Every machine path, host name and tool location those scripts use comes from here; the values live in
configs/world3d.toml (this machine's values, and nowhere else).

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # the pipeline/ folder
    import settings3d; S = settings3d.load()
    S.cluster / 'proto-aux'          # a Path (any value that is absolute after "~" expansion)
    S.host                           # a str (anything else)

Where a value comes from, last one wins:
  1. the config file: configs/world3d.toml, or the file in WORLD3D_CONFIG, or --world3d-config <file>
  2. environment WORLD3D_<KEY> (WORLD3D_DATA=/srv/hunt, WORLD3D_PYTHON=...)
  3. --world3d-set key=value on the command line (repeatable)
--world3d-config and --world3d-set are taken out of sys.argv by load(), so each script's own argument parsing never
sees them. Overrides are applied before "${key}" references are filled in, so WORLD3D_DATA moves cluster, naming,
scale ... with it.

Loading reads one small file: it creates no folder, opens nothing else and makes no network call.

Shell scripts read the same values from the environment:
    python3 pipeline/settings3d.py show [--check]     every key, its value (and whether the path exists)
    python3 pipeline/settings3d.py get <key>           one value
    python3 pipeline/settings3d.py env                 `export WORLD3D_<KEY>=...` lines, for eval in bash
"""
from __future__ import annotations

import os
import re
import shlex
import sys
import tomllib
from pathlib import Path

PREFIX = 'WORLD3D_'
REPO = Path(__file__).resolve().parent.parent          # the repository (studies/, visualizer/ ... are read from here)
DEFAULT_CONFIG = REPO / 'configs' / 'world3d.toml'
_REF = re.compile(r'\$\{(\w+)\}')
_cache = None


def _pop_args(argv):
    """Remove --world3d-config / --world3d-set from argv (in place); return them."""
    cfg, sets, out, i = None, [], argv[:1], 1
    while i < len(argv):
        a = argv[i]
        if a in ('--world3d-config', '--world3d-set') and i + 1 < len(argv):
            v = argv[i + 1]; i += 2
        elif a.startswith(('--world3d-config=', '--world3d-set=')):
            a, _, v = a.partition('='); i += 1
        else:
            out.append(a); i += 1; continue
        if a == '--world3d-config':
            cfg = v
        else:
            k, eq, val = v.partition('=')
            if not eq:
                raise SystemExit(f'--world3d-set wants key=value, got {v!r}')
            sets.append((k.strip(), val))
    argv[:] = out
    return cfg, sets


class Settings:
    def __init__(self, path, raw, source):
        self.path, self._raw, self.source, self._val = path, raw, source, {}

    def _resolve(self, key, stack=()):
        if key not in self._raw:
            raise KeyError(f'{key!r} is not a key of {self.path}')
        if key in stack:
            raise ValueError(f'{self.path}: circular reference {" -> ".join(stack + (key,))}')

        def sub(m):
            n = m.group(1)
            if n in self._raw:
                return self._resolve(n, stack + (key,))
            if n in os.environ:
                return os.environ[n]
            raise KeyError(f'{self.path}: {key} = {self._raw[key]!r} names ${{{n}}}, neither a key nor an environment variable')
        v = _REF.sub(sub, self._raw[key])
        return os.path.expanduser(v) if v.startswith('~') else v

    def get(self, key):
        if key not in self._val:
            v = self._resolve(key); self._val[key] = Path(v) if v.startswith('/') else v
        return self._val[key]

    def __getattr__(self, key):
        if key.startswith('_'):
            raise AttributeError(key)
        try:
            return self.get(key)
        except KeyError as e:
            raise AttributeError(str(e)) from None

    __getitem__ = get

    def keys(self):
        return list(self._raw)

    def env(self):
        """Every setting as WORLD3D_<KEY> strings, for subprocesses and shell scripts."""
        return {PREFIX + k.upper(): str(self.get(k)) for k in self._raw}


def load(argv=None, config=None, reload=False):
    """The settings of this process (read once; later calls return the same object unless reload=True)."""
    global _cache
    if _cache is not None and not reload and argv is None and config is None:
        return _cache
    cli_cfg, sets = _pop_args(sys.argv if argv is None else argv)
    path = Path(config or cli_cfg or os.environ.get(PREFIX + 'CONFIG') or DEFAULT_CONFIG).expanduser().resolve()
    doc = tomllib.loads(path.read_text())
    raw, source = {}, {}
    for section, table in doc.items():
        for k, v in (table.items() if isinstance(table, dict) else [(section, table)]):
            if k in raw:
                raise ValueError(f'{path}: key {k!r} appears twice (keys are one namespace across sections)')
            raw[k] = str(v); source[k] = 'config'
    for k in raw:
        e = os.environ.get(PREFIX + k.upper())
        if e is not None:
            raw[k] = e; source[k] = 'env'
    for k, v in sets:
        if k not in raw:
            raise SystemExit(f'--world3d-set {k}: not a key of {path} (keys: {", ".join(raw)})')
        raw[k] = v; source[k] = 'cli'
    s = Settings(path, raw, source)
    if argv is None and config is None:
        _cache = s
    return s


def _main():
    s = load()
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'show'
    if cmd == 'get' and len(sys.argv) == 3:
        print(s.get(sys.argv[2]))
    elif cmd == 'env':
        for k, v in s.env().items():
            print(f'export {k}={shlex.quote(v)}')
    elif cmd == 'show':
        check = '--check' in sys.argv
        print(f'# {s.path}')
        for k in s.keys():
            v = s.get(k); mark = ''
            if check and isinstance(v, Path):
                mark = '  ok' if v.exists() else '  MISSING'
            print(f'{k:22s} {v}{mark}' + ('' if s.source[k] == 'config' else f'  ({s.source[k]})'))
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    _main()
