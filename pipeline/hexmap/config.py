"""Map configuration: one TOML file describes the map, its collections and where everything lives.

Every path in a config is either absolute or relative to the config file. `${VAR}` is replaced from the environment.
Nothing here touches the disk beyond reading the file. The schema is in docs/hexmap-build.md; examples in configs/.
"""
from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    'map': {'threads': 12, 'device': 'cpu', 'url_root': '', 'title': '', 'seed': 0},
    'recipe': {'mode': 'build', 'dim': 2, 'rows_per_cell': 64, 'top': 'umap', 'center': False, 'python': '',
               'room_radius': 0.2306, 'target_room_size': 10000, 'settings': '', 'scale': 'auto'},
    'layout': {'cells_per_cluster': 110, 'clusters': 0, 'families': 0, 'scale_ladder': [0.35, 0.5, 0.7, 1.0, 1.4, 2.0, 2.8],
               'ladder_clusters': 150, 'expand': 1.3, 'members_shard_mib': 128},
    'thumbs': {'px': 128, 'shard_mib': 64, 'shard_rows': 10000},
    'naming': {'mode': 'placeholder'},
    'info': {'file_mib': 64},
    'gpu': {'lease': '', 'need_mib': 12000},
    'update': {'name': ''},
}

_VAR = re.compile(r'\$\{(\w+)\}')


def _expand(v):
    if isinstance(v, str):
        return _VAR.sub(lambda m: os.environ.get(m.group(1), ''), v)
    if isinstance(v, list):
        return [_expand(x) for x in v]
    if isinstance(v, dict):
        return {k: _expand(x) for k, x in v.items()}
    return v


PATH_KEYS = {'out', 'work', 'basemap', 'python', 'path', 'file', 'files', 'blob', 'offsets', 'rec', 'off', 'keys', 'rows', 'index',
             'source', 'model', 'shard', 'local', 'lengths', 'top15', 'cos1', 'top_positions', 'parents', 'carry_from',
             'ledger', 'settings', 'cache', 'adapter', 'fonts_dir', 'digests', 'release', 'root', 'levels_from', 'base_queries',
             'compare_to', 'carry_from_update', 'top', 'stores_dir', 'source', 'map_dir', 'dir', 'names_file', 'names_file_update'}


def _paths(v, base: Path, key=''):
    """Resolve relative paths (values under PATH_KEYS) against the config file's folder. `npz:<file>:<array>` too."""
    if isinstance(v, dict):
        if key in ('api', 'ollama'):                         # model names, URLs: not paths (only their ledger is)
            return {k: (_paths(x, base, k) if k == 'ledger' else x) for k, x in v.items()}
        return {k: _paths(x, base, k) for k, x in v.items()}
    if isinstance(v, list):
        return [_paths(x, base, key) for x in v]
    if not (isinstance(v, str) and v and key in PATH_KEYS) or v.startswith(('http:', 'https:')):
        return v
    if v.startswith('npz:'):
        f, _, arr = v[4:].rpartition(':'); return f'npz:{_paths(f, base, key)}:{arr}'
    if (key == 'python' and '/' not in v) or (key == 'top' and v in ('umap', 'dreams')):
        return v                                           # an interpreter on PATH; the recipe's built-in top layout
    return v if v.startswith('/') else str((base / v).resolve())


@dataclass
class Collection:
    key: str
    name: str
    role: str                    # 'base' or 'addition'
    raw: dict
    vectors: dict = field(default_factory=dict)
    thumbs: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)

    def get(self, k, d=None):
        return self.raw.get(k, d)


@dataclass
class Config:
    path: Path
    raw: dict

    def sec(self, name) -> dict:
        d = dict(DEFAULTS.get(name, {})); d.update(self.raw.get(name, {})); return d

    @property
    def map(self):
        return self.sec('map')

    @property
    def work(self) -> Path:
        return Path(self.map['work'])

    @property
    def out(self) -> Path:
        return Path(self.map['out'])

    @property
    def threads(self) -> int:
        return int(os.environ.get('HEXMAP_THREADS') or self.map['threads'])

    @property
    def collections(self) -> list[Collection]:
        out = []
        for c in self.raw.get('collections', []):
            out.append(Collection(key=c['key'], name=c.get('name', c['key']), role=c.get('role', 'base'), raw=c,
                                  vectors=c.get('vectors', {}), thumbs=c.get('thumbs', {}), meta=c.get('meta', {})))
        return out

    def base(self) -> Collection:
        b = [c for c in self.collections if c.role == 'base']
        if len(b) != 1:
            raise ValueError(f'{self.path}: exactly one collection must have role = "base" (found {len(b)})')
        return b[0]

    def additions(self) -> list[Collection]:
        return [c for c in self.collections if c.role == 'addition' and not c.get('skip', False)]

    def bundle_name(self, target: str) -> str:
        if target == 'base':
            return self.map['name']
        n = self.sec('update')['name']
        if not n:
            raise ValueError(f'{self.path}: [update] name is not set')
        return n

    def bundle_dir(self, target: str) -> Path:
        return self.out / self.bundle_name(target)

    def target_work(self, target: str) -> Path:
        return self.work / ('base' if target == 'base' else 'update')

    def url(self, target: str, rel: str) -> str:
        """URL of a file inside a bundle as written into manifests: relative to the bundle folder unless url_root is set."""
        root = self.map['url_root']
        return f"{root.rstrip('/')}/{self.bundle_name(target)}/{rel}" if root else rel


def load(path) -> Config:
    p = Path(path).resolve()
    raw = _paths(_expand(tomllib.loads(p.read_text())), p.parent)
    if 'include' in raw:                                   # a config may extend another one (sections merged key by key)
        parent = load((p.parent / raw.pop('include')).resolve()).raw
        merged = {**parent}
        for k, v in raw.items():
            merged[k] = {**parent.get(k, {}), **v} if isinstance(v, dict) and isinstance(parent.get(k), dict) else v
        raw = merged
    for need in ('name', 'out', 'work'):
        if need not in raw.get('map', {}):
            raise ValueError(f'{p}: [map] {need} is required')
    return Config(path=p, raw=raw)
