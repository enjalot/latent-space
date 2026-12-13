"""Orchestrate Track 1A & Track 1B GPU embeddings + hierarchies on a dedicated Colab L4 (2.73 CUs/hr).

Zero gsv GPU usage; zero interference with Atlantic-CC A100 (`atl-a1-*` sessions).
Always stops the L4 VM in a `finally:` block (unless --keep-alive is explicitly passed) so zero CUs leak.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

EXP_DIR = Path("/data2/hunt-lab/experiments/cross_align_openalex_20261208")
WORKER_PY = Path(__file__).resolve().parent / "l4_gpu_worker.py"
REMOTE_DIR = "content/oa_xalign"
CHUNK_BYTES = 256 * 1024 * 1024  # 256 MiB chunks for rock-solid Colab transfers


def run_cmd(cmd: list[str], timeout: int = 1800, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, timeout=timeout, check=check)


def colab_exec(session: str, code: str, timeout: int = 3600, retries: int = 5) -> str:
    """Execute Python code on Colab with exponential retry on transient network/websocket drops."""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as tf:
        tf.write(code)
        tmp_path = tf.name
    try:
        for att in range(1, retries + 1):
            try:
                p = subprocess.run(
                    ["colab", "--auth", "adc", "exec", "-s", session, "--timeout", "0", "-f", tmp_path],
                    text=True,
                    capture_output=True,
                    timeout=timeout,
                )
                if p.returncode == 0:
                    return p.stdout
                err_tail = (p.stderr or p.stdout or "")[-600:]
                print(f"  [colab_exec retry {att}/{retries}] rc={p.returncode}: {err_tail}", flush=True)
            except subprocess.TimeoutExpired as exc:
                print(f"  [colab_exec retry {att}/{retries}] timeout ({timeout}s): {exc}", flush=True)
            if att < retries:
                time.sleep(min(30, 5 * att))
        raise RuntimeError(f"colab_exec failed after {retries} attempts on {session}")
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def colab_run_bg_and_wait(session: str, py_cmd: str, tag: str, log_file: str, poll_s: int = 20) -> None:
    """Launch a long GPU command in the background on Colab and stream-poll progress until exit 0."""
    done_file = log_file + ".rc"
    launch_code = f"""
import os, subprocess
os.makedirs("/{REMOTE_DIR}/logs", exist_ok=True)
for p in ({log_file!r}, {done_file!r}):
    if os.path.exists(p): os.remove(p)
cmd = f"({py_cmd}) > {log_file} 2>&1; echo $? > {done_file}"
subprocess.Popen(["bash", "-lc", cmd], start_new_session=True)
print("LAUNCHED")
"""
    colab_exec(session, launch_code, timeout=120)
    print(f"[{tag}] Launched on {session} -> {log_file}", flush=True)
    last_lines = 0
    t0 = time.monotonic()
    while True:
        time.sleep(poll_s)
        poll_code = f"""
import json, os
rc = None
if os.path.exists({done_file!r}):
    rc = int(open({done_file!r}).read().strip() or -1)
lines = open({log_file!r}, errors="replace").read().splitlines() if os.path.exists({log_file!r}) else []
print(json.dumps({{"rc": rc, "n": len(lines), "tail": lines[{last_lines}:]}}))
"""
        out = colab_exec(session, poll_code, timeout=120)
        # Parse last JSON line
        jline = [ln for ln in out.strip().splitlines() if ln.startswith("{")][-1]
        st = json.loads(jline)
        for ln in st["tail"]:
            print(f"  [{tag}] {ln}", flush=True)
        last_lines = int(st["n"])
        if st["rc"] is not None:
            if int(st["rc"]) != 0:
                raise RuntimeError(f"[{tag}] Remote command exited {st['rc']} after {time.monotonic()-t0:.1f}s")
            print(f"[{tag}] Finished cleanly in {time.monotonic()-t0:.1f}s", flush=True)
            return


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(4 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def upload_file(session: str, local_p: Path, remote_rel: str) -> None:
    """Upload file (directly if <= CHUNK_BYTES, else chunked with SHA-256 verification)."""
    sz = local_p.stat().st_size
    remote_abs = "/" + remote_rel.lstrip("/")
    parent_abs = str(Path(remote_abs).parent)
    colab_exec(session, f"import os; os.makedirs({parent_abs!r}, exist_ok=True)", timeout=60)

    if sz <= CHUNK_BYTES:
        for att in range(1, 4):
            p = subprocess.run(
                ["colab", "--auth", "adc", "upload", "-s", session, str(local_p), remote_rel],
                text=True, capture_output=True, timeout=600,
            )
            if p.returncode == 0:
                print(f"  [upload] {local_p.name} ({sz/1e6:.1f} MB) -> {remote_rel}", flush=True)
                return
            print(f"  [upload retry {att}/3] {local_p.name}: {(p.stderr or p.stdout)[-200:]}", flush=True)
            time.sleep(5 * att)
        raise RuntimeError(f"Upload failed: {local_p}")

    # Chunked upload for large .npy files
    n_chunks = (sz + CHUNK_BYTES - 1) // CHUNK_BYTES
    print(f"  [upload chunked] {local_p.name} ({sz/1e9:.2f} GB) in {n_chunks} chunks...", flush=True)
    local_sha = sha256_file(local_p)
    # Check if already present with matching sha256
    chk = colab_exec(
        session,
        f"""
import hashlib, os
p = {remote_abs!r}
if os.path.exists(p) and os.path.getsize(p) == {sz}:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(4*1024*1024), b""): h.update(b)
    print("MATCH" if h.hexdigest() == {local_sha!r} else "MISMATCH")
else:
    print("MISSING")
""",
        timeout=180,
    )
    if "MATCH" in chk:
        print(f"  [upload SKIP] {local_p.name} already verified on Colab!", flush=True)
        return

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
                print(f"    [chunk {ci+1}/{n_chunks} retry {att}/3]", flush=True)
                time.sleep(5 * att)
            else:
                raise RuntimeError(f"Chunk upload failed: {local_p} part {ci}")
            chunk_p.unlink()
            print(f"    uploaded part {ci+1}/{n_chunks} ({len(data)/1e6:.0f} MB)", flush=True)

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
    assert "VERIFIED_UPLOAD" in reasm, f"Upload verification failed: {reasm}"
    print(f"  [upload VERIFIED] {local_p.name} ({sz/1e9:.2f} GB)", flush=True)


def download_file(session: str, remote_rel: str, local_p: Path) -> None:
    """Download file from Colab (chunked if > CHUNK_BYTES) with SHA-256 verification."""
    remote_abs = "/" + remote_rel.lstrip("/")
    info_out = colab_exec(
        session,
        f"""
import hashlib, json, os
p = {remote_abs!r}
sz = os.path.getsize(p)
h = hashlib.sha256()
with open(p, "rb") as f:
    for b in iter(lambda: f.read(4*1024*1024), b""): h.update(b)
print(json.dumps({{"size": sz, "sha256": h.hexdigest()}}))
""",
        timeout=180,
    )
    jline = [ln for ln in info_out.strip().splitlines() if ln.startswith("{")][-1]
    info = json.loads(jline)
    sz, rsha = int(info["size"]), str(info["sha256"])
    local_p.parent.mkdir(parents=True, exist_ok=True)
    if local_p.exists() and local_p.stat().st_size == sz and sha256_file(local_p) == rsha:
        print(f"  [download SKIP] {local_p.name} already verified locally", flush=True)
        return

    tmp_p = local_p.with_suffix(local_p.suffix + ".dl_tmp")
    if sz <= CHUNK_BYTES:
        for att in range(1, 4):
            p = subprocess.run(
                ["colab", "--auth", "adc", "download", "-s", session, remote_rel, str(tmp_p)],
                text=True, capture_output=True, timeout=600,
            )
            if p.returncode == 0 and tmp_p.exists() and sha256_file(tmp_p) == rsha:
                os.replace(tmp_p, local_p)
                print(f"  [download] {local_p.name} ({sz/1e6:.1f} MB) verified", flush=True)
                return
            print(f"  [download retry {att}/3] {local_p.name}", flush=True)
            time.sleep(5 * att)
        raise RuntimeError(f"Download failed: {remote_rel}")

    # Chunked download
    n_chunks = (sz + CHUNK_BYTES - 1) // CHUNK_BYTES
    print(f"  [download chunked] {local_p.name} ({sz/1e9:.2f} GB) in {n_chunks} chunks...", flush=True)
    colab_exec(
        session,
        f"""
import os
with open({remote_abs!r}, "rb") as src:
    for ci in range({n_chunks}):
        data = src.read({CHUNK_BYTES})
        with open(f"{remote_abs}.dlpart{{ci:03d}}", "wb") as dst:
            dst.write(data)
print("SPLIT_DONE")
""",
        timeout=300,
    )
    with open(tmp_p, "wb") as dst, tempfile.TemporaryDirectory(prefix="oa_dl_") as td:
        for ci in range(n_chunks):
            lp = Path(td) / f"part_{ci:03d}.bin"
            rp = f"{remote_rel}.dlpart{ci:03d}"
            for att in range(1, 4):
                p = subprocess.run(
                    ["colab", "--auth", "adc", "download", "-s", session, rp, str(lp)],
                    text=True, capture_output=True, timeout=600,
                )
                if p.returncode == 0 and lp.exists():
                    break
                print(f"    [dl chunk {ci+1}/{n_chunks} retry {att}/3]", flush=True)
                time.sleep(5 * att)
            else:
                raise RuntimeError(f"Chunk download failed: {rp}")
            dst.write(lp.read_bytes())
            lp.unlink()
            print(f"    downloaded part {ci+1}/{n_chunks}", flush=True)
    # Clean remote temp parts
    colab_exec(
        session,
        f"""
import os
for ci in range({n_chunks}):
    pp = f"{remote_abs}.dlpart{{ci:03d}}"
    if os.path.exists(pp): os.remove(pp)
""",
        timeout=60,
    )
    assert sha256_file(tmp_p) == rsha, f"Downloaded SHA mismatch for {local_p}"
    os.replace(tmp_p, local_p)
    print(f"  [download VERIFIED] {local_p.name} ({sz/1e9:.2f} GB)", flush=True)


def download_tar_dir(session: str, remote_dir_rel: str, local_dir: Path) -> None:
    """Tar a remote directory (uncompressed or fast zstd/gzip? uncompressed tar for binary float arrays!) and extract."""
    r_abs = "/" + remote_dir_rel.lstrip("/")
    tar_rel = remote_dir_rel.rstrip("/") + ".tar"
    tar_abs = "/" + tar_rel
    colab_exec(
        session,
        f"""
import subprocess
subprocess.run(["tar", "-cf", {tar_abs!r}, "-C", {r_abs!r}, "."], check=True)
print("TAR_OK")
""",
        timeout=300,
    )
    local_dir.mkdir(parents=True, exist_ok=True)
    local_tar = local_dir.parent / (local_dir.name + ".tar")
    download_file(session, tar_rel, local_tar)
    subprocess.run(["tar", "-xf", str(local_tar), "-C", str(local_dir)], check=True)
    local_tar.unlink()
    colab_exec(session, f"import os\nif os.path.exists({tar_abs!r}): os.remove({tar_abs!r})", timeout=60)
    print(f"  [extracted] -> {local_dir}", flush=True)


def provision_l4(session: str) -> None:
    """Ensure Colab L4 session exists (or reuse if already running)."""
    st = subprocess.run(["colab", "--auth", "adc", "sessions"], text=True, capture_output=True)
    if f"[{session}]" in st.stdout:
        print(f"[provision] Reusing existing Colab session {session}", flush=True)
        return
    for att in range(1, 20):
        print(f"[provision] Requesting Colab L4 session '{session}' (attempt {att})...", flush=True)
        p = subprocess.run(
            ["colab", "--auth", "adc", "new", "-s", session, "--gpu", "L4"],
            text=True, capture_output=True, timeout=180,
        )
        if p.returncode == 0:
            print(f"[provision] L4 session '{session}' ONLINE!", flush=True)
            return
        print(f"  [provision failed] {(p.stderr or p.stdout)[-300:]} — sleeping 60s", flush=True)
        time.sleep(60)
    raise RuntimeError(f"Could not provision Colab L4 session {session}")


def setup_remote_env(session: str) -> None:
    """Check GPU, transformers version (upgrade if needed for ModernBERT/EuroBERT), and install faiss-cpu."""
    upload_file(session, WORKER_PY, f"{REMOTE_DIR}/l4_gpu_worker.py")
    out = colab_exec(
        session,
        """
import subprocess, sys, torch, transformers
print("GPU:", torch.cuda.get_device_name(0), "VRAM_GB:", round(torch.cuda.get_device_properties(0).total_memory/1e9, 1))
print("torch:", torch.__version__, "transformers:", transformers.__version__)
# Ensure transformers >= 4.48 (for ModernBERT & EuroBERT) and faiss-cpu >= 1.10 (for e_means if available)
ver = tuple(int(x) for x in transformers.__version__.split(".")[:2])
pkgs = []
if ver < (4, 48):
    pkgs.append("transformers>=4.48.2")
try:
    import faiss
    from faiss.contrib.e_means import Emeans
    print("faiss e_means: OK")
except Exception:
    pkgs.append("faiss-cpu>=1.10.0")
if pkgs:
    print("Installing:", pkgs)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
import transformers as tf2
print("READY transformers:", tf2.__version__)
""",
        timeout=600,
    )
    print(out.strip(), flush=True)


def run_track1a(session: str) -> None:
    t1a = EXP_DIR / "track1a"
    if (t1a / "L4_DONE.json").exists():
        print("[Track 1A L4] Already complete, skipping.", flush=True)
        return
    t0 = time.monotonic()
    print("=== L4 STAGE: Track 1A (1M titles) ===", flush=True)
    r1a = f"{REMOTE_DIR}/track1a"
    upload_file(session, t1a / "titles.parquet", f"{r1a}/titles.parquet")
    upload_file(session, t1a / "query_idx.i32.npy", f"{r1a}/query_idx.i32.npy")
    upload_file(session, t1a / "gte_title.f16.npy", f"{r1a}/gte_title.f16.npy")

    # 1. Embed DenseOn-title & JinaV5-title (max_len=128)
    colab_run_bg_and_wait(
        session,
        f"python3 /{REMOTE_DIR}/l4_gpu_worker.py --task embed --parquet /{r1a}/titles.parquet "
        f"--text-col title --model denseon --max-len 128 --out-npy /{r1a}/denseon_title.f16.npy",
        tag="1A:denseon", log_file=f"/{REMOTE_DIR}/logs/1a_denseon.log",
    )
    colab_run_bg_and_wait(
        session,
        f"python3 /{REMOTE_DIR}/l4_gpu_worker.py --task embed --parquet /{r1a}/titles.parquet "
        f"--text-col title --model jinav5 --max-len 128 --out-npy /{r1a}/jinav5_title.f16.npy",
        tag="1A:jinav5", log_file=f"/{REMOTE_DIR}/logs/1a_jinav5.log",
    )

    # 2. Fit 4,096 -> 16,384 hierarchies + exact 10K kNN@100 for all three title spaces
    for name, seeds in [("denseon_title", "0,1"), ("gte_title", "0,1"), ("jinav5_title", "0")]:
        colab_run_bg_and_wait(
            session,
            f"python3 /{REMOTE_DIR}/l4_gpu_worker.py --task hierarchy "
            f"--vecs-npy /{r1a}/{name}.f16.npy --query-idx-npy /{r1a}/query_idx.i32.npy "
            f"--out-dir /{r1a}/hier_{name} --sizes 4096,16384 --seeds {seeds}",
            tag=f"1A:hier:{name}", log_file=f"/{REMOTE_DIR}/logs/1a_hier_{name}.log",
        )

    # 3. Download results back to gsv
    download_file(session, f"{r1a}/denseon_title.f16.npy", t1a / "denseon_title.f16.npy")
    download_file(session, f"{r1a}/denseon_title.f16.meta.json", t1a / "denseon_title.f16.meta.json")
    download_file(session, f"{r1a}/jinav5_title.f16.npy", t1a / "jinav5_title.f16.npy")
    download_file(session, f"{r1a}/jinav5_title.f16.meta.json", t1a / "jinav5_title.f16.meta.json")
    for name in ("denseon_title", "gte_title", "jinav5_title"):
        download_tar_dir(session, f"{r1a}/hier_{name}", t1a / f"hier_{name}")

    # Free Colab disk before Track 1B
    colab_exec(session, f"import shutil; shutil.rmtree('/{r1a}', ignore_errors=True)", timeout=60)
    (t1a / "L4_DONE.json").write_text(json.dumps({"wall_s": round(time.monotonic() - t0, 1)}, indent=2))
    print(f"=== [Track 1A L4 COMPLETE] in {time.monotonic()-t0:.1f}s ===", flush=True)


def run_track1b(session: str) -> None:
    t1b = EXP_DIR / "track1b"
    if (t1b / "L4_DONE.json").exists():
        print("[Track 1B L4] Already complete, skipping.", flush=True)
        return
    t0 = time.monotonic()
    print("=== L4 STAGE: Track 1B (500K title+abstract) ===", flush=True)
    r1b = f"{REMOTE_DIR}/track1b"
    upload_file(session, t1b / "texts.parquet", f"{r1b}/texts.parquet")
    upload_file(session, t1b / "query_idx.i32.npy", f"{r1b}/query_idx.i32.npy")

    # 1. Embed exact same 500K title+abstract strings (max_len=512) in all 3 encoders
    for mkey, out_name in [("denseon", "denseon_abs"), ("gte", "gte_abs"), ("jinav5", "jinav5_abs")]:
        colab_run_bg_and_wait(
            session,
            f"python3 /{REMOTE_DIR}/l4_gpu_worker.py --task embed --parquet /{r1b}/texts.parquet "
            f"--text-col text --model {mkey} --max-len 512 --out-npy /{r1b}/{out_name}.f16.npy",
            tag=f"1B:{mkey}", log_file=f"/{REMOTE_DIR}/logs/1b_{mkey}.log",
        )

    # 2. Fit 4,096 -> 16,384 hierarchies + exact 10K kNN@100
    for name, seeds in [("denseon_abs", "0,1"), ("gte_abs", "0,1"), ("jinav5_abs", "0")]:
        colab_run_bg_and_wait(
            session,
            f"python3 /{REMOTE_DIR}/l4_gpu_worker.py --task hierarchy "
            f"--vecs-npy /{r1b}/{name}.f16.npy --query-idx-npy /{r1b}/query_idx.i32.npy "
            f"--out-dir /{r1b}/hier_{name} --sizes 4096,16384 --seeds {seeds}",
            tag=f"1B:hier:{name}", log_file=f"/{REMOTE_DIR}/logs/1b_hier_{name}.log",
        )

    # 3. Download results back to gsv
    for name in ("denseon_abs", "gte_abs", "jinav5_abs"):
        download_file(session, f"{r1b}/{name}.f16.npy", t1b / f"{name}.f16.npy")
        download_file(session, f"{r1b}/{name}.f16.meta.json", t1b / f"{name}.f16.meta.json")
        download_tar_dir(session, f"{r1b}/hier_{name}", t1b / f"hier_{name}")

    colab_exec(session, f"import shutil; shutil.rmtree('/{r1b}', ignore_errors=True)", timeout=60)
    (t1b / "L4_DONE.json").write_text(json.dumps({"wall_s": round(time.monotonic() - t0, 1)}, indent=2))
    print(f"=== [Track 1B L4 COMPLETE] in {time.monotonic()-t0:.1f}s ===", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default="oa-xalign-l4")
    ap.add_argument("--tracks", default="1a,1b", help="Comma-separated tracks to run: 1a,1b")
    ap.add_argument("--keep-alive", action="store_true", help="Do not stop L4 VM on exit")
    args = ap.parse_args()

    tracks = [t.strip().lower() for t in args.tracks.split(",") if t.strip()]
    provision_l4(args.session)
    try:
        setup_remote_env(args.session)
        if "1a" in tracks:
            run_track1a(args.session)
        if "1b" in tracks:
            run_track1b(args.session)
    finally:
        if not args.keep_alive:
            print(f"[cleanup] Stopping Colab L4 session '{args.session}' to protect CU balance...", flush=True)
            subprocess.run(["colab", "--auth", "adc", "stop", "-s", args.session], text=True, capture_output=True)
            print(f"[cleanup] Stopped '{args.session}'.", flush=True)


if __name__ == "__main__":
    main()
