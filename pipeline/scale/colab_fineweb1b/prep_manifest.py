"""Rung 4a Manifest Builder: Scan Qdrant/FineWeb-10B data/00..09 parquet footers via HTTP Range.

Groups the ~1,019 parquet files in data/00..09 (~1.007B rows) into 100 balanced super-shards
(00..99, ~10M rows each) and saves manifest.json locally + uploads to gdrive:fineweb1b/.
"""
from __future__ import annotations

import concurrent.futures
import json
import subprocess
import time
from pathlib import Path

import pyarrow.parquet as pq
from huggingface_hub import HfApi, HfFileSystem

REPO = "Qdrant/FineWeb-10B"
SUBDIRS = [f"{i:02d}" for i in range(10)]  # data/00..data/09 -> ~1.007B rows
N_SUPER = 100
OUT = Path("/data2/hunt-lab/hexmap/build/fineweb1b/manifest.json")


def inspect_file(args: tuple[str, str]) -> dict:
    rev, rpath = args
    fs = HfFileSystem()
    full = f"datasets/{REPO}@{rev}/{rpath}"
    last = None
    for att in range(1, 5):
        try:
            with fs.open(full, "rb") as f:
                pf = pq.ParquetFile(f)
                m = pf.metadata
                rgs = [int(m.row_group(i).num_rows) for i in range(m.num_row_groups)]
                return {
                    "path": rpath,
                    "num_rows": int(m.num_rows),
                    "num_row_groups": int(m.num_row_groups),
                    "rg_rows": rgs,
                }
        except Exception as e:
            last = e
            time.sleep(min(10, 2 * att))
    raise RuntimeError(f"Failed footer {rpath}: {last}")


def main() -> None:
    t0 = time.monotonic()
    api = HfApi()
    info = api.dataset_info(REPO)
    rev = info.sha
    all_files = sorted(
        s.rfilename
        for s in info.siblings
        if s.rfilename.startswith("data/")
        and s.rfilename.endswith(".parquet")
        and s.rfilename.split("/")[1] in SUBDIRS
    )
    print(f"Repo: {REPO} @ {rev[:12]}, files in data/00..09: {len(all_files)}", flush=True)

    meta = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as ex:
        for idx, res in enumerate(ex.map(inspect_file, [(rev, f) for f in all_files]), 1):
            meta.append(res)
            if idx % 100 == 0 or idx == len(all_files):
                tot = sum(x["num_rows"] for x in meta)
                print(f"  scanned {idx}/{len(all_files)} files -> {tot:,} rows ({time.monotonic()-t0:.1f}s)", flush=True)

    meta.sort(key=lambda x: x["path"])
    total_rows = sum(x["num_rows"] for x in meta)

    # Partition into N_SUPER contiguous super-shards with ~equal file counts
    shards = []
    n_files = len(meta)
    row_off = 0
    for s in range(N_SUPER):
        a = (s * n_files) // N_SUPER
        b = ((s + 1) * n_files) // N_SUPER
        fslice = meta[a:b]
        s_rows = sum(x["num_rows"] for x in fslice)
        shards.append({
            "shard_id": s,
            "row_offset": row_off,
            "num_rows": s_rows,
            "num_files": len(fslice),
            "files": fslice,
        })
        row_off += s_rows

    assert row_off == total_rows
    doc = {
        "schema": "fineweb-1b-manifest-v1",
        "repo": REPO,
        "revision": rev,
        "subdirs": SUBDIRS,
        "total_files": len(meta),
        "total_rows": total_rows,
        "n_shards": N_SUPER,
        "dim": 768,
        "encoder": "Alibaba-NLP/gte-multilingual-base",
        "shards": shards,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc))
    print(f"Wrote {OUT} ({total_rows:,} rows across {len(meta)} files in {N_SUPER} super-shards, {time.monotonic()-t0:.1f}s)", flush=True)

    # Upload to Google Drive
    subprocess.run(["rclone", "mkdir", "gdrive:fineweb1b"], check=True)
    subprocess.run(["rclone", "copyto", str(OUT), "gdrive:fineweb1b/manifest.json"], check=True)
    print("Uploaded gdrive:fineweb1b/manifest.json", flush=True)


if __name__ == "__main__":
    main()
