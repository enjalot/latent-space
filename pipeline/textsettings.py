"""Machine settings of the text pipelines (pipeline/textworld, textnaming, icons, textpack).

Every path, host name and tool location those scripts use comes from here; the values live in configs/text.toml.

    import textsettings; S = textsettings.load()
    S.worlds / 'openalex' / 'hierarchy'          # a Path (values that are absolute after "~" expansion)
    S.host, S.ollama_url                         # a str (anything else)

Where a value comes from, last one wins:
  1. the config file: configs/text.toml beside this package, or the file in TEXT_CONFIG, or --text-config <file>
  2. environment TEXT_<KEY> (TEXT_DATA=/srv/text, TEXT_PYTHON=...)
  3. --text-set key=value on the command line (repeatable)
--text-config and --text-set are taken out of sys.argv by load(), so each script's own argument parsing never sees them.
Overrides are applied before "${key}" references are filled in, so TEXT_DATA moves worlds, naming, icons ... with it.

Loading reads one small file: it creates no folder and makes no network call.

Shell and node scripts read the same values from the environment:
    python3 pipeline/textsettings.py show [--check]     every key, its value (and whether the path exists)
    python3 pipeline/textsettings.py get <key>           one value
    python3 pipeline/textsettings.py env                 `export TEXT_<KEY>=...` lines for eval in bash
"""
from __future__ import annotations

import os
import re
import shlex
import sys
import tomllib
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / 'configs' / 'text.toml'
_REF = re.compile(r'\$\{(\w+)\}')
_cache: Settings | None = None


def _pop_args(argv: list[str]) -> tuple[str | None, list[tuple[str, str]]]:
    """Remove --text-config / --text-set from argv (in place); return them."""
    cfg, sets, out, i = None, [], [argv[0]] if argv else [], 1
    while i < len(argv):
        a = argv[i]
        if a in ('--text-config', '--text-set') and i + 1 < len(argv):
            v = argv[i + 1]; i += 2
        elif a.startswith(('--text-config=', '--text-set=')):
            a, _, v = a.partition('='); i += 1
        else:
            out.append(a); i += 1; continue
        if a == '--text-config':
            cfg = v
        else:
            k, eq, val = v.partition('=')
            if not eq:
                raise SystemExit(f'--text-set wants key=value, got {v!r}')
            sets.append((k.strip(), val))
    argv[:] = out
    return cfg, sets


class Settings:
    def __init__(self, path: Path, raw: dict[str, str], source: dict[str, str]):
        self.path, self._raw, self.source = path, raw, source
        self._val: dict[str, object] = {}

    def _resolve(self, key: str, stack=()) -> str:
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
            raise KeyError(f'{self.path}: {key} = {self._raw[key]!r} names ${{{n}}}, which is neither a key nor set in the environment')
        v = _REF.sub(sub, self._raw[key])
        return os.path.expanduser(v) if v.startswith('~') else v

    def get(self, key: str):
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

    def env(self) -> dict[str, str]:
        """Every setting as TEXT_<KEY> strings, for subprocesses and shell scripts."""
        return {f'TEXT_{k.upper()}': str(self.get(k)) for k in self._raw}


def load(argv: list[str] | None = None, config: str | os.PathLike | None = None, reload: bool = False) -> Settings:
    """The settings of this process (read once; later calls return the same object unless reload=True)."""
    global _cache
    if _cache is not None and not reload and argv is None and config is None:
        return _cache
    cli_cfg, sets = _pop_args(sys.argv if argv is None else argv)
    path = Path(config or cli_cfg or os.environ.get('TEXT_CONFIG') or DEFAULT_CONFIG).expanduser().resolve()
    doc = tomllib.loads(path.read_text())
    raw, source = {}, {}
    for section, table in doc.items():
        items = table.items() if isinstance(table, dict) else [(section, table)]
        for k, v in items:
            if k in raw:
                raise ValueError(f'{path}: key {k!r} appears twice (keys are one namespace across sections)')
            raw[k] = str(v); source[k] = 'config'
    for k in raw:
        e = os.environ.get(f'TEXT_{k.upper()}')
        if e is not None:
            raw[k] = e; source[k] = 'env'
    for k, v in sets:
        if k not in raw:
            raise SystemExit(f'--text-set {k}: not a key of {path} (keys: {", ".join(raw)})')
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
            print(f'{k:20s} {v}{mark}' + ('' if s.source[k] == 'config' else f'  ({s.source[k]})'))
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    _main()
