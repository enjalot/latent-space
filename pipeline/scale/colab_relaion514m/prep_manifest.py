"""Rung 3 (ReLAION-Natural-514M): Generate immutable 100-shard manifest for `andropar/relaion2b-natural-embeddings`."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import requests

REPO = "andropar/relaion2b-natural-embeddings"
REV = "bfc7465dcf1245bd605d35dcaf5d2177bbc2025a"
OUT = Path("/data2/hunt-lab/hexmap/build/relaion514m/manifest.json")
N_SHARDS = 100


def main():
    sess = requests.Session()
    files = []
    url = f"https://huggingface.co/api/datasets/{REPO}/tree/{REV}/data?limit=1000"
    while url:
        r = sess.get(url, timeout=60)
        r.raise_for_status()
        for it in r.json():
            if it.get("type") == "file" and it["path"].endswith(".parquet"):
                files.append({"path": it["path"], "size": int(it.get("size", 0))})
        nxt = None
        for part in r.headers.get("Link", "").split(","):
            if 'rel="next"' in part:
                nxt = part.split(";")[0].strip().strip("<>")
        url = nxt

    files.sort(key=lambda x: x["path"])
    assert len(files) >= 2200, f"unexpected file count {len(files)}"

    # Partition evenly into N_SHARDS balanced shards
    shards = []
    n = len(files)
    for s in range(N_SHARDS):
        a = (s * n) // N_SHARDS
        b = ((s + 1) * n) // N_SHARDS
        sub = files[a:b]
        shards.append({
            "shard_id": s,
            "n_files": len(sub),
            "bytes": sum(f["size"] for f in sub),
            "files": [f["path"] for f in sub],
        })

    doc = {
        "dataset": REPO,
        "revision": REV,
        "license": "CC-BY-4.0",
        "dim": 768,
        "n_files": len(files),
        "total_bytes": sum(f["size"] for f in files),
        "n_shards": N_SHARDS,
        "shards": shards,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=1))
    print(f"Wrote {OUT}: {len(files)} files ({doc['total_bytes']/2**30:.2f} GiB) -> {N_SHARDS} shards", flush=True)
    subprocess.run(["rclone", "copyto", str(OUT), "gdrive:relaion514m/manifest.json"], check=True)
    print("Uploaded gdrive:relaion514m/manifest.json", flush=True)


if __name__ == "__main__":
    main()
