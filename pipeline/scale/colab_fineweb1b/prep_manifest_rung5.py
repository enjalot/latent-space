"""Rung 5 Append-Only Manifest Builder:
Scans Qdrant/FineWeb-10B data/10..19 parquet footers via HTTP Range (~20s) and appends Segment 2
onto the immutable Rung 4a+4b manifest -> crossing the int32 wall (2,147,483,647) with int64 row IDs!

Segments:
  - Segment 0: fineweb_00_09 (data/00..09, 1,014,549,394 rows, int64 IDs 0 .. 1,014,549,393)
  - Segment 1: openalex_125m (125,130,657 rows, int64 IDs 1,014,549,394 .. 1,139,680,050)
  - Segment 2: fineweb_10_19 (data/10..19, ~1,015M rows, int64 IDs 1,139,680,051 .. ~2,155M+ > 2^31-1!)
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
SUBDIRS = [f"{i:02d}" for i in range(10, 20)]  # data/10..19 -> next ~1.015B rows!
N_SUPER = 100
R4_MAN = Path("/data2/hunt-lab/hexmap/build/fineweb1b/manifest.json")
OUT_SEG2 = Path("/data2/hunt-lab/hexmap/build/fineweb2b/manifest_seg2.json")
OUT_APPEND = Path("/data2/hunt-lab/hexmap/build/fineweb2b/manifest_2b_append.json")
N_OPENALEX = 125_130_657
INT32_MAX = (1 << 31) - 1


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
    r4 = json.loads(R4_MAN.read_text())
    rev = r4["revision"]
    n_seg0 = int(r4["total_rows"])
    seg2_global_start = n_seg0 + N_OPENALEX

    api = HfApi()
    info = api.dataset_info(REPO, revision=rev)
    all_files = sorted(
        s.rfilename
        for s in info.siblings
        if s.rfilename.startswith("data/")
        and s.rfilename.endswith(".parquet")
        and s.rfilename.split("/")[1] in SUBDIRS
    )
    print(f"Rung 5 Seg 2: {REPO} @ {rev[:12]}, files in data/10..19: {len(all_files)}", flush=True)

    meta = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as ex:
        for idx, res in enumerate(ex.map(inspect_file, [(rev, f) for f in all_files]), 1):
            meta.append(res)
            if idx % 200 == 0 or idx == len(all_files):
                tot = sum(x["num_rows"] for x in meta)
                print(f"  scanned {idx}/{len(all_files)} files -> {tot:,} rows ({time.monotonic()-t0:.1f}s)", flush=True)

    meta.sort(key=lambda x: x["path"])
    n_seg2 = sum(x["num_rows"] for x in meta)
    total_2b = seg2_global_start + n_seg2
    # Ensure we strictly exceed INT32_MAX (2,147,483,647); if slightly below, grab extra files from data/20!
    if total_2b <= INT32_MAX + 5_000_000:
        extra_files = sorted(
            s.rfilename
            for s in info.siblings
            if s.rfilename.startswith("data/20/") and s.rfilename.endswith(".parquet")
        )
        need = (INT32_MAX + 10_000_000) - total_2b
        print(f"Total {total_2b:,} near int32 wall; adding ~{need:,} rows from data/20/ to cleanly cross 2^31-1!", flush=True)
        for ef in extra_files:
            res = inspect_file((rev, ef))
            meta.append(res)
            n_seg2 += res["num_rows"]
            total_2b += res["num_rows"]
            if total_2b >= INT32_MAX + 10_000_000:
                break

    assert total_2b > INT32_MAX, f"Must cross int32 max ({INT32_MAX:,}), got {total_2b:,}"

    # Partition Seg 2 into 100 balanced super-shards with BOTH local_row_offset and global_row_offset (int64!)
    shards = []
    n_files = len(meta)
    loc_off = 0
    for s in range(N_SUPER):
        a = (s * n_files) // N_SUPER
        b = ((s + 1) * n_files) // N_SUPER
        fslice = meta[a:b]
        s_rows = sum(x["num_rows"] for x in fslice)
        shards.append({
            "shard_id": s,
            "local_row_offset": loc_off,
            "global_row_offset": seg2_global_start + loc_off,
            "num_rows": s_rows,
            "num_files": len(fslice),
            "files": fslice,
            "crosses_int32": (seg2_global_start + loc_off + s_rows) > INT32_MAX,
        })
        loc_off += s_rows
    assert loc_off == n_seg2

    seg2_doc = {
        "schema": "fineweb-2b-seg2-manifest-v1",
        "repo": REPO,
        "revision": rev,
        "total_files": len(meta),
        "total_rows": n_seg2,
        "global_row_start": seg2_global_start,
        "global_row_end": total_2b,
        "rows_above_int32_max": total_2b - (INT32_MAX + 1),
        "n_shards": N_SUPER,
        "dim": 768,
        "encoder": "Alibaba-NLP/gte-multilingual-base",
        "shards": shards,
    }
    OUT_SEG2.parent.mkdir(parents=True, exist_ok=True)
    OUT_SEG2.write_text(json.dumps(seg2_doc))

    append_doc = {
        "schema": "basemap-append-only-manifest-v1",
        "encoder": "Alibaba-NLP/gte-multilingual-base",
        "dim": 768,
        "id_dtype": "int64",
        "int32_max": INT32_MAX,
        "total_rows": total_2b,
        "rows_above_int32_max": total_2b - (INT32_MAX + 1),
        "segments": [
            {
                "segment_id": 0,
                "key": "fineweb_00_09",
                "role": "base",
                "global_row_start": 0,
                "global_row_end": n_seg0,
                "num_rows": n_seg0,
                "manifest_path": str(R4_MAN),
                "remote": "gdrive:fineweb1b",
            },
            {
                "segment_id": 1,
                "key": "openalex_125m",
                "role": "surgery",
                "global_row_start": n_seg0,
                "global_row_end": seg2_global_start,
                "num_rows": N_OPENALEX,
                "remote": "gdrive:fineweb1b/update",
            },
            {
                "segment_id": 2,
                "key": "fineweb_10_19",
                "role": "append_2b",
                "global_row_start": seg2_global_start,
                "global_row_end": total_2b,
                "num_rows": n_seg2,
                "manifest_path": str(OUT_SEG2),
                "remote": "gdrive:fineweb2b",
            },
        ],
    }
    OUT_APPEND.write_text(json.dumps(append_doc, indent=2))
    print(
        f"RUNG 5 APPEND-ONLY MANIFEST READY:\n"
        f"  Seg 0 (FineWeb 00..09): {n_seg0:>14,}\n"
        f"  Seg 1 (OpenAlex 125M) : {N_OPENALEX:>14,}\n"
        f"  Seg 2 (FineWeb 10..19): {n_seg2:>14,}\n"
        f"  TOTAL (int64)         : {total_2b:>14,} (+{total_2b - INT32_MAX - 1:,} rows past int32 max!)\n"
        f"  Wall: {time.monotonic()-t0:.1f}s",
        flush=True,
    )
    subprocess.run(["rclone", "mkdir", "gdrive:fineweb2b"], check=True)
    subprocess.run(["rclone", "copyto", str(OUT_SEG2), "gdrive:fineweb2b/manifest_seg2.json"], check=True)
    subprocess.run(["rclone", "copyto", str(OUT_APPEND), "gdrive:fineweb2b/manifest_2b_append.json"], check=True)
    print("Uploaded gdrive:fineweb2b/{manifest_seg2,manifest_2b_append}.json", flush=True)


if __name__ == "__main__":
    main()
