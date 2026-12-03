"""Rung 3 Representative-Only Thumbnail Fetcher for ReLAION-Natural-514M (2^21 = 2,097,152 cells).

Polite async aiohttp fetcher (default 8 diverse 256px WebPs per live hexagon, expanding `top10_medoids.npz`
to `--max-cands 28` diverse candidates per cell from `cell.i32.npy` to absorb LAION link rot cleanly!).
Uses hexmap's `0x80000000 | row_id` direct-ref encoding for non-rep rows (supporting up to 2.14B rows
in a single hexmap-2 collection with zero 28-bit overflow and has=True-first member sorting!).
"""
from __future__ import annotations

import argparse
import asyncio
import concurrent.futures
import io
import json
import mmap
import subprocess
import time
import warnings
from pathlib import Path

import aiohttp
import numpy as np
import pyarrow.parquet as pq
from PIL import Image

Image.MAX_IMAGE_PIXELS = 120_000_000
warnings.filterwarnings("ignore", category=Image.DecompressionBombWarning)

CHUNK_ROWS = 16384


def expand_candidates(med_rows: np.ndarray, counts: np.ndarray, cell_assign_p: Path, target_k: int, cache_p: Path) -> np.ndarray:
    """Expand top-K medoids (K=10) to `target_k` (28) diverse candidates per cell from `cell.i32.npy`."""
    if med_rows.shape[1] >= target_k:
        return med_rows
    if cache_p.exists():
        arr = np.load(cache_p)
        if arr.shape == (med_rows.shape[0], target_k):
            print(f"Loaded expanded candidate matrix {arr.shape} from {cache_p}", flush=True)
            return arr
    t0 = time.monotonic()
    n_cells, k0 = med_rows.shape
    print(f"Expanding candidates ({n_cells:,}, {k0}) -> ({n_cells:,}, {target_k}) from {cell_assign_p}...", flush=True)
    cell_mm = np.load(cell_assign_p, mmap_mode="r")
    cells_i32 = np.asarray(cell_mm, dtype=np.int32)
    order = np.argsort(cells_i32, kind="mergesort")
    cnt = np.bincount(cells_i32, minlength=n_cells)
    del cells_i32
    starts = np.empty(n_cells + 1, dtype=np.int64)
    starts[0] = 0
    np.cumsum(cnt, out=starts[1:])

    out = np.full((n_cells, target_k), -1, dtype=np.int64)
    out[:, :k0] = med_rows
    need = target_k - k0
    for cid in np.flatnonzero(cnt > 0).tolist():
        a, b = int(starts[cid]), int(starts[cid + 1])
        m = b - a
        if m <= k0:
            continue
        existing = set(int(x) for x in med_rows[cid] if x >= 0)
        picks = np.linspace(0, m - 1, num=min(m, need + k0 + 4), dtype=np.int64)
        col = k0
        for p in picks.tolist():
            r = int(order[a + p])
            if r in existing:
                continue
            existing.add(r)
            out[cid, col] = r
            col += 1
            if col >= target_k:
                break
    cache_p.parent.mkdir(parents=True, exist_ok=True)
    np.save(cache_p, out)
    print(f"Expanded candidates {out.shape} in {time.monotonic()-t0:.1f}s -> {cache_p}", flush=True)
    return out


def encode_webp(raw: bytes, px: int, quality: int = 76) -> bytes:
    try:
        im = Image.open(io.BytesIO(raw))
        if im.mode != "RGB":
            im = im.convert("RGB")
        w, h = im.size
        if w < 8 or h < 8:
            return b""
        im.thumbnail((px, px), Image.Resampling.BILINEAR)
        bio = io.BytesIO()
        im.save(bio, format="WEBP", quality=quality, method=1)
        return bio.getvalue()
    except Exception:
        return b""


class BinaryUrlIndex:
    """Memory-mapped binary URL lookup for 50M+ candidate rows (<100 MB RAM, <1s resume)."""
    def __init__(self, rows_p: Path, bin_p: Path, off_p: Path):
        self.rows = np.load(rows_p, mmap_mode="r")
        self.offs = np.load(off_p, mmap_mode="r")
        self._fp = open(bin_p, "rb")
        self._mm = mmap.mmap(self._fp.fileno(), 0, access=mmap.ACCESS_READ)

    def get_batch(self, row_ids: np.ndarray) -> dict[int, str]:
        u = np.unique(row_ids[row_ids >= 0])
        if len(u) == 0:
            return {}
        pos = np.searchsorted(self.rows, u)
        ok = (pos < len(self.rows)) & (self.rows[np.minimum(pos, len(self.rows) - 1)] == u)
        out: dict[int, str] = {}
        for r_i, p_i in zip(u[ok].tolist(), pos[ok].tolist()):
            a, b = int(self.offs[p_i]), int(self.offs[p_i + 1])
            if b > a:
                out[r_i] = self._mm[a:b].decode("utf-8", errors="ignore")
        return out

    def close(self):
        self._mm.close()
        self._fp.close()


def ensure_url_index(med_rows: np.ndarray, live_cells: np.ndarray, si: dict, rec_dir: Path, work_store: Path) -> BinaryUrlIndex:
    k = med_rows.shape[1]
    rows_p = work_store / f"cand_rows_k{k}.i64.npy"
    bin_p = work_store / f"cand_urls_k{k}.bin"
    off_p = work_store / f"cand_urls_k{k}.off.u64.npy"
    if rows_p.exists() and bin_p.exists() and off_p.exists():
        print(f"Loaded memory-mapped URL index ({rows_p.name})!", flush=True)
        return BinaryUrlIndex(rows_p, bin_p, off_p)

    t0 = time.monotonic()
    sub = med_rows[live_cells]
    all_cands = np.unique(sub[sub >= 0])
    M_c = len(all_cands)
    print(f"Building memory-mapped URL index for {M_c:,} candidate rows across {si['n_shards']} shards...", flush=True)
    offs = np.empty(M_c + 1, dtype=np.uint64)
    offs[0] = 0
    pb = 0
    cur_out = 0
    with open(bin_p, "wb", buffering=16 * 1024 * 1024) as fp:
        for sh in si["shards"]:
            sid = int(sh["shard_id"])
            sr = int(sh["start_row"])
            nr = int(sh["n_rows"])
            lo = int(np.searchsorted(all_cands, sr, side="left"))
            hi = int(np.searchsorted(all_cands, sr + nr, side="left"))
            if hi <= lo:
                continue
            loc_need = (all_cands[lo:hi] - sr).astype(np.int64)
            pf = pq.ParquetFile(rec_dir / f"rec_{sid:02d}.parquet")
            rcur = 0
            pi = 0
            nloc = len(loc_need)
            buf = []
            for batch in pf.iter_batches(batch_size=131072, columns=["url"]):
                bn = batch.num_rows
                if pi >= nloc:
                    break
                col = batch.column(0).to_pylist()
                while pi < nloc and loc_need[pi] < rcur + bn:
                    u = col[int(loc_need[pi] - rcur)]
                    b = u.encode("utf-8") if (u and isinstance(u, str) and u.startswith(("http://", "https://"))) else b""
                    buf.append(b)
                    pb += len(b)
                    cur_out += 1
                    offs[cur_out] = pb
                    pi += 1
                rcur += bn
            fp.write(b"".join(buf))
            if (sid + 1) % 20 == 0 or sid == si["n_shards"] - 1:
                print(f"  indexed shard {sid+1}/{si['n_shards']} ({cur_out:,}/{M_c:,}, {pb/2**30:.2f} GiB, {time.monotonic()-t0:.0f}s)", flush=True)
    assert cur_out == M_c, f"cur_out={cur_out} != M_c={M_c}"
    np.save(rows_p, all_cands)
    np.save(off_p, offs)
    print(f"Built binary URL index ({M_c:,} rows, {pb/2**30:.2f} GiB) in {time.monotonic()-t0:.1f}s!", flush=True)
    return BinaryUrlIndex(rows_p, bin_p, off_p)


async def fetch_one_cell(
    cell_id: int,
    cand_rows: list[int],
    url_map: dict[int, str],
    session: aiohttp.ClientSession,
    per_cell: int,
    px: int,
    pool: concurrent.futures.ThreadPoolExecutor,
    got: list[tuple[int, int, bytes]],
) -> None:
    loop = asyncio.get_running_loop()
    for r_i in cand_rows:
        url = url_map.get(r_i)
        if not url or not (url.startswith("http://") or url.startswith("https://")):
            continue
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=None, sock_connect=6, sock_read=10)) as resp:
                if resp.status != 200:
                    continue
                cl = resp.content_length
                if cl is not None and cl > 15_000_000:
                    continue
                chunks: list[bytes] = []
                n_bytes = 0
                too_big = False
                async for part in resp.content.iter_chunked(65536):
                    n_bytes += len(part)
                    if n_bytes > 15_000_000:
                        too_big = True
                        break
                    chunks.append(part)
                if too_big or n_bytes < 256:
                    continue
                data = b"".join(chunks)
            webp = await loop.run_in_executor(pool, encode_webp, data, px, 76)
            if webp:
                got.append((cell_id, r_i, webp))
                if len(got) >= per_cell:
                    break
        except Exception:
            continue


async def fetch_chunk(
    cells: np.ndarray,
    med_rows: np.ndarray,
    url_map: dict[int, str],
    per_cell: int,
    px: int,
    concurrency: int,
    per_host: int,
    pool: concurrent.futures.ThreadPoolExecutor,
) -> list[tuple[int, int, bytes]]:
    conn = aiohttp.TCPConnector(limit=concurrency, limit_per_host=per_host, ssl=False, ttl_dns_cache=600, enable_cleanup_closed=True)
    headers = {"User-Agent": "LatentLabs-Hexmap/1.0 (+https://github.com/enjalot; academic research thumbnail cache)"}
    q: asyncio.Queue[tuple[int, list[int]]] = asyncio.Queue()
    for ci in cells.tolist():
        cands = [int(x) for x in med_rows[ci] if x >= 0]
        if cands:
            q.put_nowait((ci, cands))
    out: list[tuple[int, int, bytes]] = []

    async with aiohttp.ClientSession(connector=conn, headers=headers) as session:
        async def worker() -> None:
            while True:
                try:
                    ci, cands = q.get_nowait()
                except asyncio.QueueEmpty:
                    return
                got: list[tuple[int, int, bytes]] = []
                try:
                    await asyncio.wait_for(fetch_one_cell(ci, cands, url_map, session, per_cell, px, pool, got), timeout=90.0)
                except Exception:
                    pass
                if got:
                    out.extend(got)

        n_workers = max(1, min(concurrency, q.qsize()))
        await asyncio.gather(*(worker() for _ in range(n_workers)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--medoids", type=Path, required=True)
    ap.add_argument("--cell-assign", type=Path, default=None, help="cell.i32.npy to expand candidates beyond top10_medoids")
    ap.add_argument("--max-cands", type=int, default=28)
    ap.add_argument("--shards-index", type=Path, required=True)
    ap.add_argument("--records-dir", type=Path, required=True)
    ap.add_argument("--store-dir", type=Path, required=True)
    ap.add_argument("--work-store", type=Path, required=True)
    ap.add_argument("--per-cell", type=int, default=8)
    ap.add_argument("--px", type=int, default=256)
    ap.add_argument("--concurrency", type=int, default=256)
    ap.add_argument("--per-host", type=int, default=32)
    ap.add_argument("--chunk-start", type=int, default=0)
    ap.add_argument("--chunk-end", type=int, default=-1)
    ap.add_argument("--skip-assemble", action="store_true")
    ap.add_argument("--remote-out", type=str, default="", help="Optional rclone remote dir to stream each chunk to & free local disk")
    a = ap.parse_args()

    a.store_dir.mkdir(parents=True, exist_ok=True)
    a.work_store.mkdir(parents=True, exist_ok=True)

    si = json.loads(a.shards_index.read_text())
    N = int(si["total_rows"])
    mz = np.load(a.medoids)
    med_rows = mz["rows"]  # (M, 10)
    counts = mz["counts"]
    if a.cell_assign is not None and a.max_cands > med_rows.shape[1]:
        target_k = max(a.max_cands, a.per_cell * 2 + 4)
        med_rows = expand_candidates(med_rows, counts, a.cell_assign, target_k, a.work_store / f"cands_k{target_k}.i64.npy")

    live_cells = np.flatnonzero(counts > 0)
    print(f"ReLAION-514M live cells to fetch: {len(live_cells):,} (per_cell={a.per_cell}, px={a.px}, cands={med_rows.shape[1]}, N={N:,})", flush=True)

    url_idx = ensure_url_index(med_rows, live_cells, si, a.records_dir, a.work_store)

    cells_per_shard = CHUNK_ROWS // max(1, a.per_cell)
    n_chunks = (len(live_cells) + cells_per_shard - 1) // cells_per_shard
    assert n_chunks < 16384, f"n_chunks={n_chunks} exceeds 14-bit shard index!"
    c_lo = max(0, a.chunk_start)
    c_hi = n_chunks if a.chunk_end < 0 else min(n_chunks, a.chunk_end)
    t0 = time.monotonic()
    total_ok = 0
    total_bytes = 0

    remote_done: set[str] = set()
    if a.remote_out:
        p = subprocess.run(["rclone", "lsf", f"{a.remote_out}/work"], text=True, capture_output=True)
        if p.returncode == 0:
            remote_done = {ln.strip() for ln in p.stdout.splitlines() if ln.strip()}
            print(f"Remote {a.remote_out} already has {len(remote_done)} chunks", flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        for ch in range(c_lo, c_hi):
            blob_p = a.store_dir / f"{ch:04d}.blob"
            offs_p = a.store_dir / f"{ch:04d}.offsets.u64"
            rows_p = a.work_store / f"chunk_{ch:04d}.rows.i64.npy"
            if a.remote_out and rows_p.name in remote_done:
                continue
            if blob_p.exists() and offs_p.exists() and rows_p.exists():
                r_arr = np.load(rows_p)
                total_ok += len(r_arr)
                total_bytes += blob_p.stat().st_size
                continue

            sub_cells = live_cells[ch * cells_per_shard:(ch + 1) * cells_per_shard]
            tc = time.monotonic()
            chunk_urls = url_idx.get_batch(med_rows[sub_cells].ravel())
            got = asyncio.run(fetch_chunk(sub_cells, med_rows, chunk_urls, a.per_cell, a.px, a.concurrency, a.per_host, pool))
            got_rows = np.array([g[1] for g in got], dtype=np.int64)
            blobs = [g[2] for g in got]
            off = np.zeros(len(blobs) + 1, dtype=np.uint64)
            if blobs:
                off[1:] = np.cumsum([len(b) for b in blobs], dtype=np.uint64)
            blob_p.write_bytes(b"".join(blobs))
            off.astype("<u8").tofile(offs_p)
            np.save(rows_p, got_rows)

            if a.remote_out:
                for src, dst in (
                    (blob_p, f"{a.remote_out}/store/{blob_p.name}"),
                    (offs_p, f"{a.remote_out}/store/{offs_p.name}"),
                    (rows_p, f"{a.remote_out}/work/{rows_p.name}"),
                ):
                    for att in range(1, 5):
                        r = subprocess.run(["rclone", "copyto", str(src), dst, "--drive-chunk-size=64M"], capture_output=True, text=True)
                        if r.returncode == 0:
                            break
                        time.sleep(3 * att)
                    else:
                        raise RuntimeError(f"rclone upload failed for {src}")
                blob_p.unlink(missing_ok=True)
                offs_p.unlink(missing_ok=True)
                rows_p.unlink(missing_ok=True)

            total_ok += len(got_rows)
            total_bytes += int(off[-1])
            dt = time.monotonic() - tc
            print(f"[chunk {ch+1}/{n_chunks}] {len(got_rows):,}/{len(sub_cells)*a.per_cell:,} imgs ({off[-1]/2**20:.1f} MiB, {len(got_rows)/max(dt,0.1):.0f} img/s, elapsed {(time.monotonic()-t0)/60:.1f}m)", flush=True)

    url_idx.close()
    if a.skip_assemble or c_lo > 0 or c_hi < n_chunks:
        print(f"Range [{c_lo}, {c_hi}) complete ({total_ok:,} imgs, {total_bytes/2**30:.2f} GiB). Skipping assembly.", flush=True)
        return

    # Assemble payload.u32.npy & has.npy using 0x80000000 | row_id direct refs for non-rep rows (handles up to 2.14B rows!)
    assert N < (1 << 31), f"N={N} exceeds 31-bit direct ref space!"
    total_ok = 0
    total_bytes = 0
    print(f"Assembling direct-ref payload.u32.npy & has.npy for N={N:,} across {n_chunks} shards...", flush=True)
    has = np.zeros(N, dtype=bool)
    pay = (np.arange(N, dtype=np.uint32) | np.uint32(0x80000000))
    for ch in range(n_chunks):
        r_arr = np.load(a.work_store / f"chunk_{ch:04d}.rows.i64.npy")
        local_idx = np.arange(len(r_arr), dtype=np.uint32)
        pay[r_arr] = (np.uint32(ch) << np.uint32(14)) | local_idx
        has[r_arr] = True
        total_ok += len(r_arr)
        total_bytes += (a.store_dir / f"{ch:04d}.blob").stat().st_size

    np.save(a.work_store / "payload.u32.npy", pay)
    np.save(a.work_store / "has.npy", has)
    rec = {
        "key": "relaion",
        "kind": "written",
        "encode": f"webp-{a.per_cell}x{a.px}-2m",
        "px": int(a.px),
        "dir": str(a.store_dir),
        "shards": int(n_chunks),
        "rows": int(N),
        "rep_thumbs": int(total_ok),
        "bytes": int(total_bytes),
        "missing": int(N - total_ok),
        "seconds": round(time.monotonic() - t0, 1),
    }
    (a.work_store / "store.json").write_text(json.dumps(rec, indent=1))
    print(f"ReLAION-514M representative store COMPLETE: {json.dumps(rec)}", flush=True)


if __name__ == "__main__":
    main()
