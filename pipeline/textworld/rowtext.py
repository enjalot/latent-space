"""Title / text of rows of a text-worlds hierarchy.

  from rowtext import RowText
  t = RowText('openalex');  t.title(rows) -> list[str]              (row = hierarchy row id)
  t = RowText('wikipedia'); t.title(rows); t.passage(rows); t.article(rows), t.chunk(rows)

Stores are a utf-8 blob plus (n+1) uint64 offsets: text/<name>.utf8.bin, text/<name>.offsets.u64.npy.
OpenAlex: `titles` is indexed by row. Wikipedia: `passages` by row, `titles` by article (rows.article.i32.npy).
CLI: python rowtext.py <dataset> <row> [<row> ...]
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.worlds


class Store:
    def __init__(self, d, name):
        self.off = np.load(d / f'{name}.offsets.u64.npy', mmap_mode='r'); self.blob = np.memmap(d / f'{name}.utf8.bin', np.uint8, 'r')

    def __len__(self):
        return len(self.off) - 1

    def get(self, ids):
        return [bytes(self.blob[int(self.off[i]):int(self.off[i + 1])]).decode('utf-8', 'replace') for i in np.atleast_1d(ids)]


class RowText:
    def __init__(self, dataset, root=ROOT):
        self.dir = Path(root) / dataset / 'hierarchy'; self.titles = Store(self.dir / 'text', 'titles')
        self.by_article = (self.dir / 'rows.article.i32.npy').exists()
        if self.by_article:
            self._article = np.load(self.dir / 'rows.article.i32.npy', mmap_mode='r'); self._chunk = np.load(self.dir / 'rows.chunk.i32.npy', mmap_mode='r'); self.passages = Store(self.dir / 'text', 'passages')

    def article(self, rows):
        return np.asarray(self._article[np.atleast_1d(rows)])

    def chunk(self, rows):
        return np.asarray(self._chunk[np.atleast_1d(rows)])

    def title(self, rows):
        return self.titles.get(self.article(rows) if self.by_article else rows)

    def passage(self, rows):
        return self.passages.get(rows) if self.by_article else self.title(rows)


if __name__ == '__main__':
    t = RowText(sys.argv[1]); rows = [int(x) for x in sys.argv[2:]]
    for r, a, b in zip(rows, t.title(rows), t.passage(rows)):
        print(r, '|', a, '|', b if t.by_article else '')
