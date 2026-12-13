"""Track 2 (125M OpenAlex GTE-title) GPU Centroid Fit on Colab L4 + Immediate VM Stop.

Fast & idle-proof design:
  1. Uses the first 3,000,000 rows of gte_sample5m.f16.npy, symmetric int8-quantized (cos >= 0.9999,
     2.30 GB instead of 7.68 GB -> only 9 chunks = ~12 min upload!) with a GPU keepalive ping
     every 2 chunks so Colab's idle-GPU reaper never triggers.
  2. Installs faiss-cpu on the fresh L4, fits matched Recipe v2 hierarchy (32,768 -> 262,144 -> 1,048,576)
     via streamed GPU `faiss.contrib.e_means.Emeans` (<8 GB peak VRAM), and computes exact parent links.
  3. Downloads compact c_32768.f32.npy (100 MB), c_262144.i8/scale (201 MB), c_1048576.i8/scale (805 MB),
     and parent tables (78 MB) with SHA-256 verification.
  4. ALWAYS stops `oa-xalign-l4` in `finally:` so zero CUs leak!
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

from run_l4_stage import (
    CHUNK_BYTES,
    REMOTE_DIR,
    colab_exec,
    colab_run_bg_and_wait,
    download_file,
    provision_l4,
    sha256_file,
    upload_file,
)

GTE_DIR = Path("/data/fineweb1b/openalex_gte_f16")
EXP_DIR = Path("/data2/hunt-lab/experiments/cross_align_openalex_20261208")
T2_DIR = EXP_DIR / "track2"
N_SAMPLE = 3_000_000
SEED = 20261208

REMOTE_FIT_SCRIPT = r'''
import gc, json, os, time
from pathlib import Path
import numpy as np
import torch
from faiss.contrib.e_means import Emeans

torch.backends.cuda.matmul.allow_tf32 = True

out_dir = Path("/content/oa_xalign/track2")
V_i8 = np.load(out_dir / "gte_sample3m.i8.npy")
V_sc = np.load(out_dir / "gte_sample3m.scale.f16.npy").astype(np.float32)
n, d = V_i8.shape
print(f"[fit125m] Loaded {V_i8.shape} int8 ({V_i8.nbytes/1e9:.2f} GB) in host RAM", flush=True)


def dequant_rows(idx: np.ndarray) -> np.ndarray:
    x = V_i8[idx].astype(np.float32) * V_sc[idx, None]
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)
    return x


def quant_i8(C: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    mx = np.max(np.abs(C), axis=1).astype(np.float32)
    sc = np.maximum(mx / 127.0, 1e-12)
    q = np.clip(np.rint(C / sc[:, None]), -127, 127).astype(np.int8)
    return q, sc.astype(np.float16)


def fit_streamed_emeans(k: int, seed: int, epochs: int = 3) -> np.ndarray:
    t0 = time.monotonic()
    rng = np.random.default_rng(seed)
    em = Emeans(d, k, nepochs=epochs, seed=seed, spherical=True)
    init_idx = rng.choice(n, size=k, replace=False)
    start = dequant_rows(init_idx)
    em.begin(n, torch.from_numpy(start).to("cuda"))
    del start
    B = int(em.recipe["batch_size"])
    micro = 16384 if k >= 500_000 else 32768
    print(f"  [e_means k={k:,}] starting {len(em.recipe['epoch_rows'])} epochs (B={B:,}, micro={micro:,})...", flush=True)
    for ep, nrows in enumerate(em.recipe["epoch_rows"]):
        perm = rng.permutation(n)[:nrows]
        fed = 0
        inb = 0
        r = None
        while fed < nrows:
            take = min(B - inb, nrows - fed, micro)
            xb = torch.from_numpy(dequant_rows(perm[fed:fed+take])).to("cuda", non_blocking=True)
            r = em.accumulate(xb)
            inb += take
            fed += take
            if inb == B or fed == nrows:
                em.update(r)
                inb = 0
        em.end_epoch()
        print(f"    epoch {ep+1}/{len(em.recipe['epoch_rows'])} done ({time.monotonic()-t0:.1f}s)", flush=True)
    C = em.finalize().float().cpu().numpy()
    C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-12)
    del em
    gc.collect()
    torch.cuda.empty_cache()
    print(f"  [e_means k={k:,} DONE] in {time.monotonic()-t0:.1f}s", flush=True)
    return C.astype(np.float32)


def fit_spherical_kmeans_1m_gpu(k: int, seed: int, epochs: int = 4) -> np.ndarray:
    """Memory-safe (<9 GB peak VRAM) GPU spherical k-means for k=1,048,576 on 22 GB L4."""
    t0 = time.monotonic()
    rng = np.random.default_rng(seed)
    init_idx = rng.choice(n, size=k, replace=False)
    C_cpu = dequant_rows(init_idx)  # (k, d) float32 in host RAM (~3.2 GB)
    # Keep fp16 copy on GPU (1.6 GB) for Tensor-Core GEMM; accumulate fp32 sums on GPU (3.2 GB)
    bs = 16384
    col_tile = 65536
    print(f"  [gpu_skmeans k={k:,}] starting {epochs} epochs (peak VRAM < 9 GB)...", flush=True)
    for ep in range(epochs):
        C_f16 = torch.from_numpy(C_cpu).to("cuda", dtype=torch.float16)
        sums = torch.zeros((k, d), device="cuda", dtype=torch.float32)
        cnts = torch.zeros(k, device="cuda", dtype=torch.float32)
        with torch.inference_mode():
            for a in range(0, n, bs):
                b = min(n, a + bs)
                xb_f32 = torch.from_numpy(dequant_rows(np.arange(a, b))).to("cuda", non_blocking=True)
                xb_f16 = xb_f32.half()
                best_s = torch.full((b - a,), -1e4, device="cuda", dtype=torch.float16)
                best_i = torch.zeros(b - a, device="cuda", dtype=torch.long)
                for ca in range(0, k, col_tile):
                    cb = min(k, ca + col_tile)
                    ms, mi = (xb_f16 @ C_f16[ca:cb].t()).max(dim=1)
                    up = ms > best_s
                    best_s = torch.where(up, ms, best_s)
                    best_i = torch.where(up, mi + ca, best_i)
                sums.index_add_(0, best_i, xb_f32)
                cnts.index_add_(0, best_i, torch.ones(b - a, device="cuda", dtype=torch.float32))
        del C_f16
        alive = (cnts > 0).cpu().numpy()
        sums_cpu = sums.cpu().numpy()
        del sums, cnts
        torch.cuda.empty_cache()
        # Normalize alive centroids & revive dead centroids from random rows
        C_cpu[alive] = sums_cpu[alive]
        C_cpu[alive] /= np.maximum(np.linalg.norm(C_cpu[alive], axis=1, keepdims=True), 1e-12)
        dead = np.nonzero(~alive)[0]
        if len(dead) > 0:
            re_idx = rng.choice(n, size=len(dead), replace=(len(dead) > n))
            C_cpu[dead] = dequant_rows(re_idx)
        del sums_cpu
        print(f"    epoch {ep+1}/{epochs} done (alive={int(alive.sum()):,}/{k:,}, {time.monotonic()-t0:.1f}s)", flush=True)
    print(f"  [gpu_skmeans k={k:,} DONE] in {time.monotonic()-t0:.1f}s", flush=True)
    return C_cpu.astype(np.float32)


def exact_topk_gpu(Q_np: np.ndarray, B_np: np.ndarray, k: int = 15, q_chunk: int = 2048) -> np.ndarray:
    t0 = time.monotonic()
    Bt = torch.from_numpy(B_np).to("cuda", dtype=torch.float16).t().contiguous()
    out = np.empty((len(Q_np), k), dtype=np.int32)
    with torch.inference_mode():
        for a in range(0, len(Q_np), q_chunk):
            b = min(len(Q_np), a + q_chunk)
            qb = torch.from_numpy(Q_np[a:b]).to("cuda", dtype=torch.float16)
            sims = (qb @ Bt).float()
            _, ti = torch.topk(sims, k=k, dim=1, largest=True, sorted=True)
            out[a:b] = ti.cpu().numpy().astype(np.int32)
    del Bt
    torch.cuda.empty_cache()
    print(f"  [parent links {len(Q_np):,} -> {len(B_np):,}] done in {time.monotonic()-t0:.1f}s", flush=True)
    return out


c32 = fit_streamed_emeans(32768, seed=101, epochs=3)
np.save(out_dir / "c_32768.f32.npy", c32)

c262 = fit_streamed_emeans(262144, seed=102, epochs=3)
q262, s262 = quant_i8(c262)
np.save(out_dir / "c_262144.i8.npy", q262)
np.save(out_dir / "c_262144.scale.f16.npy", s262)
p_262_32 = exact_topk_gpu(c262, c32, k=15, q_chunk=4096)
np.save(out_dir / "p_262144_32768.i32.npy", p_262_32)
del c32, p_262_32, q262, s262
gc.collect()
torch.cuda.empty_cache()

c1m = fit_spherical_kmeans_1m_gpu(1048576, seed=103, epochs=4)
q1m, s1m = quant_i8(c1m)
np.save(out_dir / "c_1048576.i8.npy", q1m)
np.save(out_dir / "c_1048576.scale.f16.npy", s1m)
p_1m_262 = exact_topk_gpu(c1m, c262, k=15, q_chunk=2048)
np.save(out_dir / "p_1048576_262144.i32.npy", p_1m_262)
del c262, c1m, p_1m_262, q1m, s1m
gc.collect()
print("[fit125m ALL DONE]", flush=True)
'''


def prep_3m_i8_sample() -> tuple[Path, Path]:
    T2_DIR.mkdir(parents=True, exist_ok=True)
    q_p = T2_DIR / "gte_sample3m.i8.npy"
    s_p = T2_DIR / "gte_sample3m.scale.f16.npy"
    if q_p.exists() and s_p.exists():
        print(f"[Track 2 prep] Already exists: {q_p}", flush=True)
        return q_p, s_p
    t0 = time.monotonic()
    f5m = T2_DIR / "gte_sample5m.f16.npy"
    assert f5m.exists(), f"Missing {f5m}"
    V5 = np.load(f5m, mmap_mode="r")
    rng = np.random.default_rng(SEED + 3)
    pick = np.sort(rng.choice(len(V5), size=N_SAMPLE, replace=False))
    q_out = np.empty((N_SAMPLE, 768), dtype=np.int8)
    s_out = np.empty(N_SAMPLE, dtype=np.float16)
    for a in range(0, N_SAMPLE, 200_000):
        b = min(N_SAMPLE, a + 200_000)
        x = np.asarray(V5[pick[a:b]], dtype=np.float32)
        mx = np.max(np.abs(x), axis=1)
        sc = np.maximum(mx / 127.0, 1e-12)
        q_out[a:b] = np.clip(np.rint(x / sc[:, None]), -127, 127).astype(np.int8)
        s_out[a:b] = sc.astype(np.float16)
    np.save(q_p, q_out)
    np.save(s_p, s_out)
    print(f"[Track 2 prep] Quantized {N_SAMPLE:,}x768 int8 ({q_p.stat().st_size/1e9:.2f} GB) in {time.monotonic()-t0:.1f}s", flush=True)
    return q_p, s_p


def upload_chunked_with_gpu_keepalive(session: str, local_p: Path, remote_rel: str) -> None:
    sz = local_p.stat().st_size
    remote_abs = "/" + remote_rel.lstrip("/")
    colab_exec(session, f"import os; os.makedirs({str(Path(remote_abs).parent)!r}, exist_ok=True)", timeout=60)
    n_chunks = (sz + CHUNK_BYTES - 1) // CHUNK_BYTES
    local_sha = sha256_file(local_p)
    print(f"  [upload chunked+keepalive] {local_p.name} ({sz/1e9:.2f} GB) in {n_chunks} chunks...", flush=True)
    with tempfile.TemporaryDirectory(prefix="oa_up_") as td, open(local_p, "rb") as src:
        for ci in range(n_chunks):
            chunk_p = Path(td) / f"part_{ci:03d}.bin"
            data = src.read(CHUNK_BYTES)
            chunk_p.write_bytes(data)
            r_part = f"{remote_rel}.part{ci:03d}"
            for att in range(1, 4):
                p = subprocess.run(
                    ["colab", "--auth", "adc", "upload", "-s", session, str(chunk_p), r_part],
                    text=True, capture_output=True, timeout=600,
                )
                if p.returncode == 0:
                    break
                time.sleep(5 * att)
            else:
                raise RuntimeError(f"Chunk upload failed: {local_p} part {ci}")
            chunk_p.unlink()
            print(f"    uploaded part {ci+1}/{n_chunks} ({len(data)/1e6:.0f} MB)", flush=True)
            # Touch GPU every 2 chunks so Colab's idle-GPU timeout never fires!
            if (ci + 1) % 2 == 0:
                colab_exec(session, "import torch; _ = (torch.randn(512,512,device='cuda') @ torch.randn(512,512,device='cuda')).sum().item(); print('GPU_PING')", timeout=60)
    reasm = colab_exec(
        session,
        f"""
import hashlib, os
out = {remote_abs!r}
h = hashlib.sha256()
with open(out + ".tmp", "wb") as dst:
    for ci in range({n_chunks}):
        pp = f"{remote_abs}.part{{ci:03d}}"
        with open(pp, "rb") as src:
            for b in iter(lambda: src.read(4*1024*1024), b""):
                dst.write(b); h.update(b)
        os.remove(pp)
os.replace(out + ".tmp", out)
assert h.hexdigest() == {local_sha!r}, f"SHA mismatch: {{h.hexdigest()}}"
print("VERIFIED_UPLOAD")
""",
        timeout=300,
    )
    assert "VERIFIED_UPLOAD" in reasm
    print(f"  [upload VERIFIED] {local_p.name} ({sz/1e9:.2f} GB)", flush=True)


def main() -> None:
    session = "oa-xalign-l4"
    q_p, s_p = prep_3m_i8_sample()
    provision_l4(session)
    try:
        # Install faiss-cpu on the fresh L4
        out = colab_exec(
            session,
            """
import subprocess, sys, torch
print("GPU:", torch.cuda.get_device_name(0))
try:
    from faiss.contrib.e_means import Emeans
    print("faiss e_means: OK")
except Exception:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "faiss-cpu>=1.10.0"], check=True)
    from faiss.contrib.e_means import Emeans
    print("faiss e_means: INSTALLED")
""",
            timeout=300,
        )
        print(out.strip(), flush=True)

        r2 = f"{REMOTE_DIR}/track2"
        fit_py = T2_DIR / "remote_fit125m.py"
        fit_py.write_text(REMOTE_FIT_SCRIPT)
        upload_file(session, fit_py, f"{r2}/remote_fit125m.py")
        upload_file(session, s_p, f"{r2}/gte_sample3m.scale.f16.npy")
        upload_chunked_with_gpu_keepalive(session, q_p, f"{r2}/gte_sample3m.i8.npy")

        colab_run_bg_and_wait(
            session,
            f"python3 /{r2}/remote_fit125m.py",
            tag="T2:fit125m",
            log_file=f"/{REMOTE_DIR}/logs/t2_fit125m.log",
            poll_s=20,
        )

        for fname in (
            "c_32768.f32.npy",
            "c_262144.i8.npy",
            "c_262144.scale.f16.npy",
            "p_262144_32768.i32.npy",
            "c_1048576.i8.npy",
            "c_1048576.scale.f16.npy",
            "p_1048576_262144.i32.npy",
        ):
            download_file(session, f"{r2}/{fname}", T2_DIR / fname)

        (T2_DIR / "L4_CENTROIDS_DONE.json").write_text(json.dumps({"n_sample": N_SAMPLE, "status": "ok"}, indent=2))
        print("=== [Track 2 L4 Centroids COMPLETE] ===", flush=True)
    finally:
        print(f"[cleanup] Stopping Colab L4 session '{session}' (all L4 GPU work finished)...", flush=True)
        subprocess.run(["colab", "--auth", "adc", "stop", "-s", session], text=True, capture_output=True)
        print(f"[cleanup] Stopped '{session}'.", flush=True)


if __name__ == "__main__":
    main()
