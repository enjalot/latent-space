"""Prepare deterministic 64-shard manifest for Rung 2: laion/laion-audio-xl-embeddings (M, 640d, ~365M rows)
plus metadata & redistributable audio file lists from laion/laion-audio-xl.
"""
import argparse, json, os, urllib.request
from pathlib import Path

EMB_REPO = 'laion/laion-audio-xl-embeddings'
AUD_REPO = 'laion/laion-audio-xl'
EMB_CONFIG = 'M'


def list_tree(repo: str, sha: str, prefix: str, headers: dict) -> list[dict]:
    files = []
    url = f'https://huggingface.co/api/datasets/{repo}/tree/{sha}/{prefix.rstrip("/")}'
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
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=Path('/data2/hunt-lab/hexmap/build/audioxl365m/manifest.json'))
    ap.add_argument('--n-shards', type=int, default=64)
    a = ap.parse_args()

    tok = (Path.home() / '.cache/huggingface/token').read_text().strip()
    H = {'Authorization': f'Bearer {tok}'}

    emb_meta = json.loads(urllib.request.urlopen(urllib.request.Request(f'https://huggingface.co/api/datasets/{EMB_REPO}', headers=H), timeout=30).read())
    aud_meta = json.loads(urllib.request.urlopen(urllib.request.Request(f'https://huggingface.co/api/datasets/{AUD_REPO}', headers=H), timeout=30).read())
    emb_sha = emb_meta['sha']
    aud_sha = aud_meta['sha']

    print(f'Listing {EMB_REPO} ({EMB_CONFIG}/train, valid, test)...', flush=True)
    emb_files = []
    for sub in (f'{EMB_CONFIG}/train', f'{EMB_CONFIG}/valid', f'{EMB_CONFIG}/test'):
        emb_files.extend(list_tree(EMB_REPO, emb_sha, sub, H))
    print(f'  found {len(emb_files)} embedding parquet files ({sum(f["size"] for f in emb_files)/2**30:.1f} GiB full)', flush=True)

    print(f'Listing {AUD_REPO} (open, sharealike, noncommercial, links)...', flush=True)
    aud_groups = {}
    for sub in ('open', 'sharealike', 'noncommercial', 'links'):
        fs = list_tree(AUD_REPO, aud_sha, sub, H)
        aud_groups[sub] = [f['path'] for f in fs]
        print(f'  {sub}: {len(fs)} files ({sum(f["size"] for f in fs)/2**30:.1f} GiB)', flush=True)

    # Partition embedding files into n_shards balanced contiguous shards
    n_shards = min(a.n_shards, len(emb_files))
    base_n, rem = divmod(len(emb_files), n_shards)
    shards = []
    pos = 0
    for si in range(n_shards):
        cnt = base_n + (1 if si < rem else 0)
        chunk = emb_files[pos:pos + cnt]
        pos += cnt
        shards.append({
            'shard_id': si,
            'files': [f['path'] for f in chunk],
            'n_files': len(chunk),
            'compressed_bytes': sum(f['size'] for f in chunk),
        })

    doc = {
        'emb_dataset': EMB_REPO,
        'emb_config': EMB_CONFIG,
        'emb_revision': emb_sha,
        'aud_dataset': AUD_REPO,
        'aud_revision': aud_sha,
        'dim': 640,
        'expected_rows': 364959166,
        'sample_target': 20000000,
        'eval_queries': 4096,
        'n_emb_files': len(emb_files),
        'n_shards': n_shards,
        'shards': shards,
        'aud_files': aud_groups,
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(doc, indent=2))
    print(f'Wrote {a.out} ({n_shards} shards)', flush=True)


if __name__ == '__main__':
    main()
