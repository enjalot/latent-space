"""Rung 2 Phase 4a (Colab High-RAM CPU): Crash-proof, fast 32-bin waveform glyph (~15 MB gz) + 3s 20kbps Opus
hover/click preview packer from redistributable `laion/laion-audio-xl` (`open/`, `sharealike/`) Parquets.

Upgrades:
  - Keep-alive `requests.Session()` with Content-Length check + per-file `try/except` (1 bad file never crashes!)
  - Fast `-t 8` ffmpeg decode -> highest-RMS 3s window -> 32-bin RMS + 20kbps Opus (`workers=12`)
  - Incremental Drive checkpointing every 120 files (so waveforms.bin.gz + opus_cells.bin + opus_meta.json.gz are always safe!)
"""
from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import requests


def rclone_cmd(args: list[str], retries: int = 4) -> None:
    for attempt in range(1, retries + 1):
        p = subprocess.run(["rclone", *args], text=True, capture_output=True)
        if p.returncode == 0:
            return
        print(f"[rclone retry {attempt}/{retries}] {args[:3]}: {p.stderr[-200:]}", flush=True)
        time.sleep(min(30, 5 * attempt))
    raise RuntimeError(f"rclone failed: {args}")


_TLS = threading.local()


def get_session(tok: str) -> requests.Session:
    s = getattr(_TLS, "sess", None)
    if s is None:
        s = requests.Session()
        s.headers.update({"Authorization": f"Bearer {tok}"})
        ad = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
        s.mount("https://", ad)
        _TLS.sess = s
    return s


def decode_waveform_and_opus(audio_bytes: bytes, duration_s: float = 3.0, n_bins: int = 32) -> tuple[bytes, bytes]:
    try:
        p_dec = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
             "-t", "8", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
            input=audio_bytes, capture_output=True, timeout=12,
        )
        if p_dec.returncode != 0 or len(p_dec.stdout) < 4000:
            return b"", b""
        pcm = np.frombuffer(p_dec.stdout, dtype=np.float32)
        sr = 16000
        win = int(duration_s * sr)
        if len(pcm) > win:
            step = sr // 2
            best_e, best_s = -1.0, 0
            for s in range(0, len(pcm) - win + 1, step):
                seg = pcm[s:s + win]
                e = float(np.dot(seg, seg))
                if e > best_e:
                    best_e, best_s = e, s
            clip = pcm[best_s:best_s + win]
        else:
            clip = pcm

        bins = np.array_split(clip, n_bins)
        rms = np.array([float(np.sqrt(np.mean(b * b) + 1e-12)) if len(b) else 0.0 for b in bins], dtype=np.float32)
        peak = float(rms.max())
        wf_u8 = np.clip(np.rint(rms / max(peak, 1e-6) * 255.0), 0, 255).astype(np.uint8).tobytes()

        dur_actual = len(clip) / float(sr)
        fade_out_st = max(0.0, dur_actual - 0.05)
        p_enc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error",
             "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
             "-af", f"afade=t=in:st=0:d=0.04,afade=t=out:st={fade_out_st:.3f}:d=0.05",
             "-c:a", "libopus", "-b:a", "20k", "-vbr", "on", "-application", "audio", "-f", "ogg", "pipe:1"],
            input=clip.astype("<f4").tobytes(), capture_output=True, timeout=12,
        )
        if p_enc.returncode != 0 or len(p_enc.stdout) < 200:
            return b"", b""
        return wf_u8, p_enc.stdout
    except Exception:
        return b"", b""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--remote-root", type=str, default="gdrive:audioxl365m")
    ap.add_argument("--work", type=Path, default=Path("/content/work_aud_opus"))
    ap.add_argument("--splits", type=str, default="open,sharealike")
    ap.add_argument("--max-files", type=int, default=0)
    ap.add_argument("--workers", type=int, default=12)
    a = ap.parse_args()

    a.work.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(a.manifest.read_text())
    tok = os.environ.get("HF_TOKEN") or (Path.home() / ".cache/huggingface/token").read_text().strip()

    print("Loading cell_id & audio_id index from Drive...", flush=True)
    if not (a.work / "shards_index.json").exists():
        rclone_cmd(["copyto", f"{a.remote_root}/shards_index.json", str(a.work / "shards_index.json")])
    if not (a.work / "cell.i32.npy").exists():
        rclone_cmd(["copyto", f"{a.remote_root}/map_v2_2d/cell.i32.npy", str(a.work / "cell.i32.npy"), "--multi-thread-streams=4"])
    if not (a.work / "cos1.f32.npy").exists():
        rclone_cmd(["copyto", f"{a.remote_root}/map_v2_2d/cos1.f32.npy", str(a.work / "cos1.f32.npy"), "--multi-thread-streams=4"])
    aid_dir = a.work / "aids"
    aid_dir.mkdir(exist_ok=True)
    si = json.loads((a.work / "shards_index.json").read_text())
    if len(list(aid_dir.glob("*.audio_id.i64.npy"))) < int(si["n_shards"]):
        rclone_cmd(["copy", f"{a.remote_root}/shards", str(aid_dir), "--include", "*.audio_id.i64.npy", "--transfers=8"])

    N = int(si["total_rows"])
    aids = np.concatenate([np.load(aid_dir / f"shard_{s:02d}.audio_id.i64.npy") for s in range(si["n_shards"])])
    cells = np.load(a.work / "cell.i32.npy", mmap_mode="r")
    cos1 = np.load(a.work / "cos1.f32.npy", mmap_mode="r")
    assert len(aids) == N
    order = np.argsort(aids)
    aids_s = aids[order]
    del aids

    M = 1 << 20
    wf_arr = np.zeros((M, 33), dtype=np.uint8)
    cell_done = np.zeros(M, dtype=bool)
    cell_meta: dict[int, dict] = {}

    opus_dir = a.work / "opus"
    opus_dir.mkdir(exist_ok=True)
    SHARD_CAP = 64 * 1024 * 1024
    shard_idx = 0
    cur_buf = bytearray()
    idx_dt = np.dtype([("shard", "<u2"), ("res", "<u2"), ("length", "<u4"), ("offset", "<u8")])
    cell_idx = np.zeros(M, dtype=idx_dt)

    def flush_shard():
        nonlocal shard_idx, cur_buf
        if not cur_buf:
            return
        sp = opus_dir / f"opus_{shard_idx:04d}.opuspack"
        sp.write_bytes(cur_buf)
        rclone_cmd(["copyto", str(sp), f"{a.remote_root}/opus/{sp.name}", "--drive-chunk-size=128M"])
        sp.unlink(missing_ok=True)
        shard_idx += 1
        cur_buf = bytearray()

    def save_checkpoint(files_done: int, total_files: int, final: bool = False):
        wf_p = a.work / "waveforms.bin"
        wf_gz_p = a.work / "waveforms.bin.gz"
        wf_p.write_bytes(wf_arr.tobytes())
        wf_gz_p.write_bytes(gzip.compress(wf_arr.tobytes(), compresslevel=6 if not final else 9))
        idx_p = a.work / "opus_cells.bin"
        cell_idx.tofile(idx_p)
        meta_p = a.work / "opus_meta.json.gz"
        meta_p.write_bytes(gzip.compress(json.dumps({str(k): v for k, v in cell_meta.items()}, separators=(",", ":")).encode(), 6 if not final else 9))
        summary = {
            "cells_packed": packed,
            "files_scanned": files_done,
            "total_files": total_files,
            "opus_shards": shard_idx,
            "waveforms_gz_mib": round(wf_gz_p.stat().st_size / 2**20, 2),
            "wall_s": round(time.monotonic() - t0, 1),
            "complete": final,
        }
        (a.work / "opus_summary.json").write_text(json.dumps(summary, indent=2))
        for fp in (wf_p, wf_gz_p, idx_p, meta_p, a.work / "opus_summary.json"):
            rclone_cmd(["copyto", str(fp), f"{a.remote_root}/opus/{fp.name}", "--drive-chunk-size=128M"])
        print(f"  [CHECKPOINT {files_done}/{total_files}] {json.dumps(summary)}", flush=True)

    files = []
    for sp_name in a.splits.split(","):
        sp_name = sp_name.strip()
        files.extend(manifest["aud_files"].get(sp_name, []))
    if a.max_files > 0:
        files = files[:a.max_files]
    print(f"Scanning {len(files)} redistributable audio parquets ({a.splits}) with {a.workers} workers...", flush=True)

    repo = manifest["aud_dataset"]
    rev = manifest["aud_revision"]
    t0 = time.monotonic()
    packed = 0
    errors = 0

    def dl_file(rp: str, dst: Path) -> Path | None:
        url = f"https://huggingface.co/datasets/{repo}/resolve/{rev}/{rp}"
        sess = get_session(tok)
        for att in range(1, 4):
            try:
                with sess.get(url, stream=True, timeout=(20, 120)) as r:
                    r.raise_for_status()
                    exp = int(r.headers.get("Content-Length") or 0)
                    got = 0
                    with open(dst, "wb", buffering=4 * 1024 * 1024) as out:
                        for ch in r.iter_content(chunk_size=4 * 1024 * 1024):
                            if ch:
                                out.write(ch)
                                got += len(ch)
                    if got < 1024 or (exp > 0 and got != exp):
                        dst.unlink(missing_ok=True)
                        raise IOError("truncated")
                return dst
            except Exception:
                time.sleep(2 * att)
        return None

    raw_dir = a.work / "raw_aud"
    raw_dir.mkdir(exist_ok=True)
    WAVE = 8
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        for w0 in range(0, len(files), WAVE):
            wave = files[w0:w0 + WAVE]
            local_ps = list(pool.map(lambda pair: dl_file(pair[1], raw_dir / f"f_{pair[0]}.parquet"), enumerate(wave)))
            for lp in local_ps:
                if lp is None or not lp.exists():
                    errors += 1
                    continue
                try:
                    t = pq.read_table(lp, columns=["audio_id", "audio", "spectral_centroid_hz", "tax_l1", "short_caption", "license", "attribution"])
                    faids = t["audio_id"].to_numpy(zero_copy_only=False).astype(np.int64)
                    pos = np.searchsorted(aids_s, faids)
                    valid_m = (pos < N) & (aids_s[np.minimum(pos, N - 1)] == faids)
                    v_idx = np.flatnonzero(valid_m)
                    if len(v_idx) == 0:
                        continue
                    grows = order[pos[v_idx]]
                    cids = np.asarray(cells[grows], dtype=np.int32)
                    c1s = np.asarray(cos1[grows], dtype=np.float32)
                    todo_items = []
                    seen_in_file = set()
                    for li in np.argsort(-c1s):
                        ci = int(cids[li])
                        if cell_done[ci] or ci in seen_in_file:
                            continue
                        seen_in_file.add(ci)
                        row_i = int(v_idx[li])
                        aud_obj = t["audio"][row_i].as_py()
                        ab = aud_obj.get("bytes") if isinstance(aud_obj, dict) else None
                        if ab:
                            sc_hz = t["spectral_centroid_hz"][row_i].as_py()
                            todo_items.append((ci, int(faids[row_i]), ab, float(sc_hz or 1000.0),
                                               t["tax_l1"][row_i].as_py() or "",
                                               t["short_caption"][row_i].as_py() or "",
                                               t["license"][row_i].as_py() or "",
                                               t["attribution"][row_i].as_py() or ""))
                    if todo_items:
                        res = list(pool.map(lambda x: decode_waveform_and_opus(x[2]), todo_items))
                        for item, (wf, op) in zip(todo_items, res):
                            if not wf or not op:
                                continue
                            ci, aid_i, _, sc_hz, tl1, cap, lic, attr = item
                            if len(cur_buf) + len(op) > SHARD_CAP:
                                flush_shard()
                            off = len(cur_buf)
                            cur_buf.extend(op)
                            cell_idx[ci] = (shard_idx, 0, len(op), off)
                            wf_arr[ci, :32] = np.frombuffer(wf, dtype=np.uint8)
                            sc_u8 = int(np.clip((np.log2(max(sc_hz, 100.0) / 100.0) / np.log2(80.0)) * 255.0, 0, 255))
                            wf_arr[ci, 32] = sc_u8
                            cell_done[ci] = True
                            cell_meta[ci] = {"aid": aid_i, "l1": tl1, "cap": cap[:120], "lic": lic, "attr": attr[:80]}
                            packed += 1
                except Exception as exc:
                    errors += 1
                    print(f"  [skip bad file] {exc}", flush=True)
                finally:
                    lp.unlink(missing_ok=True)

            done_n = min(w0 + WAVE, len(files))
            if (w0 // WAVE + 1) % 5 == 0 or done_n >= len(files):
                print(f"  scanned {done_n}/{len(files)} parquets -> packed {packed:,} cells ({shard_idx} shards, err={errors}, {(time.monotonic()-t0)/60:.1f}m)", flush=True)
            if done_n < len(files) and done_n % 160 == 0:
                flush_shard()
                save_checkpoint(done_n, len(files), final=False)

    flush_shard()
    save_checkpoint(len(files), len(files), final=True)
    print(f"AUDIO-XL WAVEFORMS + OPUS COMPLETE: packed={packed:,} cells, shards={shard_idx}, err={errors}", flush=True)


if __name__ == "__main__":
    main()
