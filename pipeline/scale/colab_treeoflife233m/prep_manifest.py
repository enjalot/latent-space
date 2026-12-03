"""Prepare deterministic 47-shard manifest for Rung 1: imageomics/TreeOfLife-200M-Embeddings (bioclip-2_float16).

Queries HuggingFace API once for exact commit SHA and all 666 parquet file paths + sizes,
partitions them into 47 balanced shards (~14-15 parquet files / ~5.0M rows / ~3.8 GB int8+scale each),
and writes /data2/hunt-lab/hexmap/build/treeoflife233m/manifest.json.
"""
import argparse, json, os, urllib.request
from pathlib import Path

REPO = 'imageomics/TreeOfLife-200M-Embeddings'
PREFIX = 'bioclip-2_float16/'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=Path('/data2/hunt-lab/hexmap/build/treeoflife233m/manifest.json'))
    ap.add_argument('--n-shards', type=int, default=47)
    a = ap.parse_args()

    tok_path = Path.home() / '.cache/huggingface/token'
    tok = tok_path.read_text().strip() if tok_path.exists() else os.environ.get('HF_TOKEN', '')
    headers = {'Authorization': f'Bearer {tok}'} if tok else {}

    print(f'Fetching HF dataset metadata for {REPO}...', flush=True)
    meta = json.loads(urllib.request.urlopen(
        urllib.request.Request(f'https://huggingface.co/api/datasets/{REPO}', headers=headers), timeout=30
    ).read())
    sha = meta['sha']

    # Fetch file sizes via HF tree API (paginated)
    files = []
    url = f'https://huggingface.co/api/datasets/{REPO}/tree/{sha}/{PREFIX.rstrip("/")}'
    while url:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            items = json.loads(resp.read())
            for it in items:
                if it.get('type') == 'file' and it['path'].endswith('.parquet'):
                    files.append({'path': it['path'], 'size': int(it.get('size', 0))})
            link = resp.headers.get('Link', '')
            nxt = None
            for part in link.split(','):
                if 'rel="next"' in part:
                    nxt = part.split(';')[0].strip().strip('<>')
            url = nxt

    files.sort(key=lambda x: x['path'])
    assert len(files) > 0, 'No parquet files found!'
    total_bytes = sum(f['size'] for f in files)
    print(f'Found {len(files)} parquet files (sha={sha[:12]}, total={total_bytes/2**30:.2f} GiB compressed)', flush=True)

    # Contiguous balanced partition into n_shards by byte size (preserves file ordering deterministically)
    n_shards = min(a.n_shards, len(files))
    shards = []
    # Exact file-count balanced split (since all 666 files are ~490 MiB each)
    base_n, rem = divmod(len(files), n_shards)
    pos = 0
    for si in range(n_shards):
        cnt = base_n + (1 if si < rem else 0)
        chunk = files[pos:pos + cnt]
        pos += cnt
        shards.append({
            'shard_id': si,
            'files': [f['path'] for f in chunk],
            'compressed_bytes': sum(f['size'] for f in chunk),
            'n_files': len(chunk),
        })
    assert pos == len(files)

    out_doc = {
        'dataset': REPO,
        'config': 'bioclip-2_float16',
        'revision': sha,
        'dim': 768,
        'expected_rows': 233055986,
        'sample_target': 20000000,
        'eval_queries': 4096,
        'n_files': len(files),
        'n_shards': n_shards,
        'total_compressed_bytes': total_bytes,
        'shards': shards,
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out_doc, indent=2))
    print(f'Wrote {a.out} ({n_shards} shards, {shards[0]["n_files"]}-{shards[-1]["n_files"]} files/shard)', flush=True)


if __name__ == '__main__':
    main()
