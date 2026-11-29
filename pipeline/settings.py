"""Machine settings of the pipelines: every machine path, host name and tool location a script uses comes from here.

One loader, one file of values per pipeline family:

  family    config file             env prefix   flags                               used by
  world3d   configs/world3d.toml    WORLD3D_     --world3d-config, --world3d-set    pipeline/{cluster,world3d,naming,scale,render,search}, explainers
  text      configs/text.toml       TEXT_        --text-config, --text-set          pipeline/{textworld,textnaming,icons,textpack}

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # the pipeline/ folder
    import settings; CFG = settings.load('world3d')
    CFG.cluster / 'proto-aux'        # a Path (any value that is absolute after "~" expansion)
    CFG.host                         # a str (anything else)
    settings.REPO                    # the repository this file is in

Where a value comes from, last one wins:
  1. the family's config file, or the file in <PREFIX>CONFIG (WORLD3D_CONFIG=...), or --<family>-config <file>
  2. environment <PREFIX><KEY> (WORLD3D_DATA=/srv/hunt, TEXT_PYTHON=...)
  3. --<family>-set key=value on the command line (repeatable)
The flags are taken out of sys.argv by load(), so each script's own argument parsing never sees them. Overrides are
applied before "${key}" references are filled in, so WORLD3D_DATA moves cluster, naming, scale ... with it.
In a config, keys are one flat namespace (section names are for reading only); "${key}" is another key of the same file,
"${VAR}" an environment variable, a leading "~" the home folder.

Loading reads one small file: it creates no folder, opens nothing else and makes no network call.
Map configs (pipeline/hexmap, configs/bl1m.toml, configs/monet104.toml) describe a map, not a machine: see pipeline/README.md.

Shell and node scripts read the same values:
    python3 pipeline/settings.py <family> show [--check]     every key, its value (and whether the path exists)
    python3 pipeline/settings.py <family> get <key>           one value
    python3 pipeline/settings.py <family> env                 `export <PREFIX><KEY>=...` lines, for eval in bash
"""
from __future__ import annotations

import os
import re
import shlex
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FAMILIES = {'world3d': ('WORLD3D_', REPO / 'configs' / 'world3d.toml'), 'text': ('TEXT_', REPO / 'configs' / 'text.toml')}
_REF = re.compile(r'\$\{(\w+)\}')
_cache: dict[str, 'Settings'] = {}


def _pop_args(family, argv):
    """Remove --<family>-config / --<family>-set from argv (in place); return them."""
    fc, fs = f'--{family}-config', f'--{family}-set'
    cfg, sets, out, i = None, [], argv[:1], 1
    while i < len(argv):
        a = argv[i]
        if a in (fc, fs) and i + 1 < len(argv):
            v = argv[i + 1]; i += 2
        elif a.startswith((fc + '=', fs + '=')):
            a, _, v = a.partition('='); i += 1
        else:
            out.append(a); i += 1; continue
        if a == fc:
            cfg = v
        else:
            k, eq, val = v.partition('=')
            if not eq:
                raise SystemExit(f'{fs} wants key=value, got {v!r}')
            sets.append((k.strip(), val))
    argv[:] = out
    return cfg, sets


class Settings:
    def __init__(self, family, prefix, path, raw, source):
        self.family, self.prefix, self.path, self._raw, self.source, self._val = family, prefix, path, raw, source, {}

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
        """Every setting as <PREFIX><KEY> strings, for subprocesses and shell scripts."""
        return {self.prefix + k.upper(): str(self.get(k)) for k in self._raw}


def load(family, argv=None, config=None, reload=False):
    """The settings of one family for this process (read once; later calls return the same object unless reload=True)."""
    if family not in FAMILIES:
        raise ValueError(f'unknown settings family {family!r} (one of {", ".join(FAMILIES)})')
    if family in _cache and not reload and argv is None and config is None:
        return _cache[family]
    prefix, default = FAMILIES[family]
    cli_cfg, sets = _pop_args(family, sys.argv if argv is None else argv)
    path = Path(config or cli_cfg or os.environ.get(prefix + 'CONFIG') or default).expanduser().resolve()
    doc = tomllib.loads(path.read_text())
    raw, source = {}, {}
    for section, table in doc.items():
        for k, v in (table.items() if isinstance(table, dict) else [(section, table)]):
            if k in raw:
                raise ValueError(f'{path}: key {k!r} appears twice (keys are one namespace across sections)')
            raw[k] = str(v); source[k] = 'config'
    for k in raw:
        e = os.environ.get(prefix + k.upper())
        if e is not None:
            raw[k] = e; source[k] = 'env'
    for k, v in sets:
        if k not in raw:
            raise SystemExit(f'--{family}-set {k}: not a key of {path} (keys: {", ".join(raw)})')
        raw[k] = v; source[k] = 'cli'
    s = Settings(family, prefix, path, raw, source)
    if argv is None and config is None:
        _cache[family] = s
    return s


def _main():
    if len(sys.argv) < 2 or sys.argv[1] not in FAMILIES:
        raise SystemExit(__doc__)
    family = sys.argv.pop(1); s = load(family)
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
