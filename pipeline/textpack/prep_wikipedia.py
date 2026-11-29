"""Wikipedia passages with their ORIGINAL case, accents and punctuation, recovered locally.

The 120-token chunks (`wiki_chunks` in configs/text.toml) are `tokenizer.decode()` output (lower case, accents
stripped, spaces around punctuation). The dump they were cut from is still on disk
(`wiki_dump`, 11 GB), and the cut is deterministic (bert-base-uncased, windows of 120
tokens, stride 108, [CLS]/[SEP] counted), so re-tokenising with character offsets gives each passage's exact span
in the article text. Row order and count are checked against the chunk parquets (id, chunk_index).

Per shard s (same shard / row order as the chunk parquets and the embedding .npy files), under src/wikipedia/NN/:
  seg.utf8.bin, seg.off.u64.npy (rows+1)  article text cut at passage STARTS (no overlap): segment i = text[start_i : start_{i+1}]
  tail.u16.npy (rows)                     UTF-16 units of segment i+1 that also belong to passage i (the 12-token overlap)
  art.u32.npy (rows)                      article ordinal within the shard
  art.start.u32.npy (articles+1)          first row of each article
  art.title.utf8.bin, art.title.off.u32.npy (articles+1)
  art.urlok.u8.npy (articles)             1 if url == https://en.wikipedia.org/wiki/ + quote(title)
  art.url.json                            {ordinal: url} for the exceptions
  stats.json
"""
import glob, json, os, sys, time
from pathlib import Path
from urllib.parse import quote
import numpy as np, pyarrow.parquet as pq
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

RAW = f'{S.wiki_dump}/train-%05d-of-00041.parquet'
CH = f'{S.wiki_chunks}/data-%05d-of-00041.parquet'
OUT = S.pack / 'src/wikipedia'
W, STRIDE, OV = 120, 108, 12


def shard(i):
    os.environ['RAYON_NUM_THREADS'] = '2'; os.environ['TOKENIZERS_PARALLELISM'] = 'true'
    from tokenizers import Tokenizer
    d = OUT / f'{i:02d}'
    if (d / 'stats.json').exists(): return json.loads((d / 'stats.json').read_text())
    d.mkdir(parents=True, exist_ok=True); t0 = time.time()
    tok = Tokenizer.from_file(glob.glob(f'{S.hf_home}/hub/models--sentence-transformers--all-MiniLM-L6-v2/snapshots/*/tokenizer.json')[0]); tok.no_truncation(); tok.no_padding()
    src = pq.read_table(RAW % i).to_pydict(); na = len(src['id'])
    segs = []; tails = []; art = []; astart = [0]; urlok = np.ones(na, np.uint8); urlx = {}
    pass_bytes = 0; ntok = 0; u16 = lambda s: len(s.encode('utf-16-le')) // 2
    for b in range(0, na, 2000):
        texts = src['text'][b:b + 2000]; encs = tok.encode_batch(texts)
        for k, (text, e) in enumerate(zip(texts, encs)):
            a = b + k; n = len(e.ids); ntok += n
            if n <= W:
                segs.append(text); tails.append(0); art.append(a); pass_bytes += len(text.encode())
            else:
                st = []; en = []; s = 0; ci = 0
                while s < n:
                    end = min(s + W, n)
                    if end - s < OV and ci > 0: break
                    st.append(0 if s == 0 else e.token_to_chars(s)[0]); en.append(e.token_to_chars(end - 1 if end < n else n - 2)[1]); s += STRIDE; ci += 1
                for j in range(ci):
                    last = j == ci - 1; seg = text[st[j]:(en[j] if last else st[j + 1])]; segs.append(seg)
                    tl = 0 if last else max(0, u16(text[st[j + 1]:en[j]])); tails.append(min(tl, 65535)); art.append(a)
                    pass_bytes += len(text[st[j]:en[j]].encode())
            astart.append(len(segs))
            u = 'https://en.wikipedia.org/wiki/' + quote(src['title'][a])   # the dump's own rule (spaces as %20); shards made before this fix have meaningless urlok / art.url.json
            if u != src['url'][a]: urlok[a] = 0; urlx[a] = src['url'][a]
    # check against the chunk parquet
    ch = pq.read_table(CH % i, columns=['id', 'chunk_index']); assert ch.num_rows == len(segs), (i, ch.num_rows, len(segs))
    cid = ch['id'].to_pylist(); cci = ch['chunk_index'].to_numpy(); astart = np.asarray(astart, np.uint32); art = np.asarray(art, np.uint32)
    assert (cci == np.arange(len(segs)) - astart[art]).all(); assert all(cid[int(astart[a])] == src['id'][a] for a in range(0, na, 97) if astart[a + 1] > astart[a])
    enc = [s.encode() for s in segs]; off = np.r_[0, np.cumsum([len(x) for x in enc])].astype(np.uint64)
    (d / 'seg.utf8.bin').write_bytes(b''.join(enc)); np.save(d / 'seg.off.u64.npy', off); np.save(d / 'tail.u16.npy', np.asarray(tails, np.uint16))
    np.save(d / 'art.u32.npy', art); np.save(d / 'art.start.u32.npy', astart)
    te = [t.encode() for t in src['title']]; (d / 'art.title.utf8.bin').write_bytes(b''.join(te)); np.save(d / 'art.title.off.u32.npy', np.r_[0, np.cumsum([len(x) for x in te])].astype(np.uint32))
    np.save(d / 'art.urlok.u8.npy', urlok); (d / 'art.url.json').write_text(json.dumps(urlx))
    st = dict(shard=i, rows=len(segs), articles=na, tokens=int(ntok), seg_bytes=int(off[-1]), passage_bytes=int(pass_bytes), title_bytes=int(sum(len(x) for x in te)),
              url_not_derivable=int((urlok == 0).sum()), seconds=round(time.time() - t0, 1))
    (d / 'stats.json').write_text(json.dumps(st)); return st


if __name__ == '__main__':
    from concurrent.futures import ProcessPoolExecutor
    ids = [int(a) for a in sys.argv[1:]] or list(range(41))
    with ProcessPoolExecutor(2) as ex:   # 4 at once passed 24 GB and was killed
        for st in ex.map(shard, ids): print(json.dumps(st), flush=True)
