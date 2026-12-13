"""Colab A100/L4/H100 Driver for Atlantic-CC Rung A1 — Seamless Handoff & Parallel Hybrid Mode!

Runs on `gsv` and coordinates through the EXACT SAME `/data/atlantic-cc/rung_a1/state.sqlite` as the local RTX 5090 worker:
  - Claims shards from the BACK of the queue (`order=desc`) by default so it can run EITHER instead of `gsv`
    (when `gsv` is paused for other research) OR in parallel with `gsv` (zero duplicate work!).
  - Uploads only ~330 KB (`rung_a1_worker.py`, `queue_a1.json`, `encoder_lock.json`, `parity_ref_64.npz`).
  - Launches ONE warm `rung_a1_worker.py --mode colab --inbox-dir ...` process on Colab so `torch.compile` warmup
    and the 64-doc parity gate run ONLY ONCE per Colab session.
  - Pipelines GPU compute of shard `k+1` while downloading, SHA-256 verifying, and atomically committing shard `k`
    to `/data/atlantic-cc/rung_a1/shards/shard_NNNNNN/`, then immediately cleans shard `k` off Colab NVMe.
  - Tracks real Colab CU spend via `colab --auth adc usage`, respects `--max-cus`, `--n-shards`, `PAUSE_COLAB`,
    and SIGINT/SIGTERM, and ALWAYS stops the Colab VM cleanly in `finally:`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

SCRIPT_DIR = Path(__file__).resolve().parent
WORKER_SCRIPT = SCRIPT_DIR / "rung_a1_worker.py"

STOP_REQUESTED = False


def _sig_handler(signum, _frame):
    global STOP_REQUESTED
    STOP_REQUESTED = True
    print(f"\n[colab-driver signal {signum}] Stopping cleanly after current download/shard and releasing VM...", flush=True)


def run_colab(args_list: list[str], check: bool = True, timeout: int = 300) -> subprocess.CompletedProcess:
    cmd = ["colab", "--auth", "adc"] + args_list
    r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
    if check and r.returncode != 0:
        msg = f"colab {' '.join(args_list)} exited {r.returncode}\nSTDOUT: {(r.stdout or '')[-800:]}\nSTDERR: {(r.stderr or '')[-800:]}"
        print(msg, flush=True)
        raise RuntimeError(msg)
    return r


def get_cu_balance() -> tuple[float | None, float | None]:
    """Return (balance_cus, rate_per_hr) from `colab --auth adc usage`."""
    try:
        r = run_colab(["usage"], check=False, timeout=30)
        txt = (r.stdout or "") + "\n" + (r.stderr or "")
        m_bal = re.search(r"Current balance:\s*([0-9.]+)\s*compute units", txt)
        m_rate = re.search(r"Usage rate:\s*([0-9.]+)/hr", txt)
        bal = float(m_bal.group(1)) if m_bal else None
        rate = float(m_rate.group(1)) if m_rate else None
        return bal, rate
    except Exception:
        return None, None


def colab_exec_py(session: str, code: str, timeout: int = 120, retries: int = 5) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as tf:
        tf.write(code)
        tf_path = tf.name
    try:
        last_err: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                r = run_colab(["exec", "-s", session, "--timeout", "0", "-f", tf_path], check=True, timeout=timeout)
                return r.stdout or ""
            except Exception as e:
                last_err = e
                if attempt < retries:
                    wait_s = min(30, 5 * attempt)
                    print(f"  [colab_exec retry {attempt}/{retries}] {str(e).splitlines()[0][:140]}; sleeping {wait_s}s...", flush=True)
                    time.sleep(wait_s)
        assert last_err is not None
        raise last_err
    finally:
        try:
            os.unlink(tf_path)
        except OSError:
            pass


def download_remote_file(session: str, remote_rel: str, local_dst: Path, allow_chunk_fallback: bool = True) -> None:
    """Download file from Colab (`/content/...` -> `content/...`), with automatic 64MB chunk fallback."""
    local_dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = local_dst.parent / f".dl_{local_dst.name}"
    if tmp_dst.exists():
        tmp_dst.unlink()

    try:
        run_colab(["download", "-s", session, remote_rel, str(tmp_dst)], check=True, timeout=600)
        if tmp_dst.exists() and tmp_dst.stat().st_size > 0:
            os.replace(tmp_dst, local_dst)
            return
    except Exception as e:
        if not allow_chunk_fallback:
            raise
        print(f"  [download fallback] direct download of {remote_rel} failed ({e}); splitting into 64MB chunks...", flush=True)

    # Chunked fallback: split remotely into 64MB parts, download each, reassemble, cleanup remote chunks
    remote_abs = "/" + remote_rel.lstrip("/")
    chunk_dir_abs = f"{remote_abs}.chunks"
    chunk_dir_rel = chunk_dir_abs.lstrip("/")
    out = colab_exec_py(
        session,
        f"""
import json, os, shutil
src = {remote_abs!r}
cd = {chunk_dir_abs!r}
shutil.rmtree(cd, ignore_errors=True)
os.makedirs(cd, exist_ok=True)
chunk_sz = 64 * 1024 * 1024
names = []
with open(src, 'rb') as f:
    i = 0
    while True:
        buf = f.read(chunk_sz)
        if not buf:
            break
        nm = f'part_{{i:03d}}'
        with open(os.path.join(cd, nm), 'wb') as out:
            out.write(buf)
        names.append(nm)
        i += 1
print('CHUNKS_JSON:' + json.dumps(names))
""",
        timeout=180,
    )
    m = re.search(r"CHUNKS_JSON:(\[.*\])", out)
    if not m:
        raise RuntimeError(f"Chunk split failed on Colab: {out[:400]}")
    parts = json.loads(m.group(1))
    try:
        with open(tmp_dst, "wb") as fout:
            for nm in parts:
                p_local = local_dst.parent / f".chunk_{nm}"
                for dl_try in range(1, 4):
                    try:
                        run_colab(["download", "-s", session, f"{chunk_dir_rel}/{nm}", str(p_local)], check=True, timeout=300)
                        break
                    except Exception as ce:
                        if dl_try == 3:
                            raise
                        print(f"  [chunk {nm} retry {dl_try}/3] {str(ce).splitlines()[0][:120]}", flush=True)
                        time.sleep(5 * dl_try)
                with open(p_local, "rb") as fin:
                    shutil.copyfileobj(fin, fout, length=8 << 20)
                p_local.unlink(missing_ok=True)
        os.replace(tmp_dst, local_dst)
    finally:
        try:
            colab_exec_py(session, f"import shutil; shutil.rmtree({chunk_dir_abs!r}, ignore_errors=True)", timeout=60)
        except Exception:
            pass


def resolve_shard_target_dir(shards_dir: Path, sid: int, archive_dir: Path | None, min_free_gb: float = 150.0) -> tuple[Path, Path | None]:
    link_p = shards_dir / f"shard_{sid:06d}"
    if archive_dir is not None:
        free_gb = shutil.disk_usage(shards_dir).free / 1e9
        if sid >= 259 or free_gb < min_free_gb:
            archive_dir.mkdir(parents=True, exist_ok=True)
            return archive_dir / f"shard_{sid:06d}", link_p
    return link_p, None


def verify_and_commit_shard(tmp_dir: Path, final_dir: Path, expected_sid: int, symlink_target: Path | None = None) -> dict[str, Any]:
    """Verify SHA-256, byte lengths, and Parquet row count locally before atomic commit."""
    m_p = tmp_dir / "manifest.json"
    v_p = tmp_dir / "vec_i8.bin"
    s_p = tmp_dir / "vec_scale.f16"
    p_p = tmp_dir / "meta.parquet"

    manifest = json.loads(m_p.read_text())
    assert int(manifest["shard_id"]) == expected_sid, f"shard_id mismatch: {manifest['shard_id']} vs {expected_sid}"
    rows = int(manifest["rows"])
    dim = int(manifest["dim"])
    assert v_p.stat().st_size == rows * dim == int(manifest["vec_bytes"]), "vec_i8.bin size mismatch"
    assert s_p.stat().st_size == rows * 2 == int(manifest["scale_bytes"]), "vec_scale.f16 size mismatch"
    assert p_p.stat().st_size == int(manifest["meta_bytes"]), "meta.parquet size mismatch"
    assert pq.ParquetFile(p_p).metadata.num_rows == rows, "meta.parquet row count mismatch"

    h = hashlib.sha256()
    with open(v_p, "rb") as f:
        while True:
            b = f.read(8 << 20)
            if not b:
                break
            h.update(b)
    got_sha = h.hexdigest()
    assert got_sha == manifest["vec_sha256"], f"SHA-256 mismatch: {got_sha} != {manifest['vec_sha256']}"

    if final_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    else:
        os.replace(tmp_dir, final_dir)
    if symlink_target is not None and not symlink_target.exists() and not symlink_target.is_symlink():
        os.symlink(final_dir, symlink_target)
    return manifest


def claim_next_shard(db_path: Path, owner: str, order: str = "desc", lease_ttl_s: float = 1800.0) -> int | None:
    now = time.time()
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE;")
        conn.execute(
            """
            UPDATE shards
            SET status = 'pending', owner = NULL, leased_at = NULL, heartbeat_at = NULL
            WHERE status = 'leased' AND COALESCE(heartbeat_at, leased_at, 0) < ?
            """,
            (now - lease_ttl_s,),
        )
        ord_sql = "DESC" if order == "desc" else "ASC"
        row = conn.execute(
            f"""
            SELECT shard_id FROM shards
            WHERE status = 'pending'
            ORDER BY
                CASE rung WHEN 'A1' THEN 1 WHEN 'A2' THEN 2 WHEN 'A3' THEN 3 ELSE 4 END ASC,
                shard_id {ord_sql}
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            conn.execute("COMMIT;")
            return None
        sid = int(row[0])
        conn.execute(
            "UPDATE shards SET status = 'leased', owner = ?, leased_at = ?, heartbeat_at = ?, error_msg = NULL WHERE shard_id = ?",
            (owner, now, now, sid),
        )
        conn.execute("COMMIT;")
        return sid
    except BaseException:
        conn.execute("ROLLBACK;")
        raise
    finally:
        conn.close()


def heartbeat_shards(db_path: Path, sids: list[int], owner: str) -> None:
    if not sids:
        return
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        now = time.time()
        for sid in sids:
            conn.execute(
                "UPDATE shards SET heartbeat_at = ? WHERE shard_id = ? AND owner = ? AND status = 'leased'",
                (now, sid, owner),
            )
        conn.commit()
    finally:
        conn.close()


def mark_done(db_path: Path, manifest: dict[str, Any], owner: str) -> None:
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        conn.execute(
            """
            UPDATE shards
            SET status = 'done', owner = ?, finished_at = ?, heartbeat_at = ?,
                actual_rows = ?, elapsed_s = ?, docs_per_s = ?,
                vec_bytes = ?, meta_bytes = ?, vec_sha256 = ?, error_msg = NULL
            WHERE shard_id = ?
            """,
            (
                owner, time.time(), time.time(),
                int(manifest["rows"]), float(manifest["elapsed_s"]), float(manifest["e2e_docs_per_s"]),
                int(manifest["vec_bytes"]), int(manifest["meta_bytes"]), manifest["vec_sha256"],
                int(manifest["shard_id"]),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def release_shards(db_path: Path, sids: list[int], owner: str, err: str | None = None) -> None:
    if not sids:
        return
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        for sid in sids:
            conn.execute(
                "UPDATE shards SET status = 'pending', owner = NULL, leased_at = NULL, heartbeat_at = NULL, error_msg = ? "
                "WHERE shard_id = ? AND owner = ? AND status = 'leased'",
                ((err or "")[:500] if err else None, sid, owner),
            )
        conn.commit()
    finally:
        conn.close()


def cleanup_orphan_atl_sessions() -> None:
    """Stop any stale `atl-a1-*` Colab sessions before starting a fresh single VM."""
    try:
        r = run_colab(["sessions"], check=False, timeout=30)
        txt = (r.stdout or "") + "\n" + (r.stderr or "")
        for name in sorted(set(re.findall(r"\batl-a1-[a-z0-9-]+\b", txt))):
            print(f"[orphan guard] Stopping stale Colab session `{name}` before launching fresh VM...", flush=True)
            run_colab(["stop", "-s", name], check=False, timeout=90)
    except Exception as e:
        print(f"[orphan guard] Warning checking sessions: {e}", flush=True)


def main() -> None:
    signal.signal(signal.SIGTERM, _sig_handler)
    signal.signal(signal.SIGINT, _sig_handler)

    ap = argparse.ArgumentParser(description="Colab A100/L4/H100 shard worker driver for Atlantic-CC Rung A1->A3")
    ap.add_argument("--work-dir", type=Path, default=Path("/data/atlantic-cc/rung_a1"))
    ap.add_argument("--archive-dir", type=Path, default=Path("/archive/datasets/atlantic-cc-v1/shards"))
    ap.add_argument("--gpu", choices=["A100", "L4", "H100"], default="A100")
    ap.add_argument("--n-shards", type=int, default=0, help="Max shards to run in this session (0 = until queue empty or --max-cus)")
    ap.add_argument("--max-cus", type=float, default=700.0, help="Hard CU spend cap for this session")
    ap.add_argument("--min-balance-cus", type=float, default=100.0, help="Never let account balance drop below this many CUs")
    ap.add_argument("--order", choices=["desc", "asc"], default="desc", help="Default desc so Colab & gsv (asc) never collide")
    ap.add_argument("--session", type=str, default="", help="Optional explicit session name")
    args = ap.parse_args()

    work_dir: Path = args.work_dir
    db_path = work_dir / "state.sqlite"
    shards_dir = work_dir / "shards"
    pause_colab = work_dir / "PAUSE_COLAB"

    if pause_colab.exists():
        print(f"[pause] {pause_colab} exists — exiting cleanly.", flush=True)
        return

    # Quick check: any pending shards at all?
    conn_chk = sqlite3.connect(str(db_path), timeout=15.0)
    n_pend = conn_chk.execute("SELECT COUNT(*) FROM shards WHERE status='pending'").fetchone()[0]
    conn_chk.close()
    if n_pend == 0:
        print("[queue] 0 pending shards left — all done! Exiting cleanly.", flush=True)
        return

    bal_start, _ = get_cu_balance()
    print(
        f"=== Atlantic-CC Colab Driver (gpu={args.gpu}, max_cus={args.max_cus}, min_bal={args.min_balance_cus}, "
        f"n_shards={args.n_shards or 'all'}, pending={n_pend}) ===",
        flush=True,
    )
    print(f"Starting Colab balance: {bal_start} CUs", flush=True)
    if bal_start is not None and bal_start <= args.min_balance_cus:
        print(f"[budget] Colab balance ({bal_start:.2f}) <= --min-balance-cus ({args.min_balance_cus:.2f}) — exiting cleanly.", flush=True)
        return

    cleanup_orphan_atl_sessions()

    session = args.session or f"atl-a1-{args.gpu.lower()}-{int(time.time()) % 100000}"
    owner = f"colab-{args.gpu.lower()}-{session}"

    leased_sids: list[int] = []
    done_count = 0
    done_docs = 0
    t_session0 = time.monotonic()

    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.execute(
        "INSERT INTO runs(run_id, owner, hardware, started_at, note) VALUES (?, ?, ?, ?, ?)",
        (owner, owner, f"Colab-{args.gpu}", time.time(), f"max_cus={args.max_cus},order={args.order}"),
    )
    conn.commit()
    conn.close()

    vm_started = False
    try:
        # Provision Colab VM with clean retry loop on 503 Service Unavailable (0 CUs spent while waiting!)
        attempt = 0
        while not STOP_REQUESTED and not pause_colab.exists():
            attempt += 1
            session = args.session or f"atl-a1-{args.gpu.lower()}-{int(time.time()) % 100000}"
            print(f"[1/4] Provisioning Colab {args.gpu} session `{session}` (attempt {attempt})...", flush=True)
            try:
                run_colab(["new", "--gpu", args.gpu, "-s", session], check=True, timeout=480)
                vm_started = True
                break
            except Exception as e:
                err_s = str(e)
                if "Service Unavailable" in err_s or "503" in err_s or "capacity" in err_s.lower() or "timed out" in err_s.lower():
                    wait_s = min(300, 120 + 60 * min(attempt - 1, 3))
                    print(
                        f"[capacity] Colab {args.gpu} temporarily unavailable (0 CUs spent). "
                        f"Retrying in {wait_s}s (gsv continues in parallel)...",
                        flush=True,
                    )
                    for _ in range(wait_s):
                        if STOP_REQUESTED or pause_colab.exists():
                            break
                        time.sleep(1)
                    continue
                raise
        if not vm_started:
            print("[pause/stop] Exiting cleanly before VM provisioning.", flush=True)
            return

        print("[2/4] Uploading worker + manifest + lock + 64-doc parity fixture (~330 KB)...", flush=True)
        colab_exec_py(
            session,
            "import os; [os.makedirs(p, exist_ok=True) for p in ['/content/atl_a1/inbox', '/content/atl_a1/out', '/content/atl_a1/scratch']]",
            timeout=60,
        )
        for lp, rp in [
            (WORKER_SCRIPT, "content/atl_a1/rung_a1_worker.py"),
            (work_dir / "queue_a1.json", "content/atl_a1/queue_a1.json"),
            (work_dir / "encoder_lock.json", "content/atl_a1/encoder_lock.json"),
            (work_dir / "parity_ref_64.npz", "content/atl_a1/parity_ref_64.npz"),
        ]:
            run_colab(["upload", "-s", session, str(lp), rp], check=True, timeout=120)

        print("[3/4] Starting warm GPU worker (compiles 4 static shapes ONCE + runs 64-doc parity gate)...", flush=True)
        colab_exec_py(
            session,
            """
import os, subprocess, sys
# Leave 2 CPU cores free for Jupyter HTTP + download streaming so colab_cli's 10s read timeout never fires!
env = os.environ.copy()
n_cpu = os.cpu_count() or 4
env["RAYON_NUM_THREADS"] = str(max(2, n_cpu - 2))
env["OMP_NUM_THREADS"] = str(max(2, n_cpu - 2))
env["TOKENIZERS_PARALLELISM"] = "true"
cmd = [
    sys.executable, "/content/atl_a1/rung_a1_worker.py",
    "--mode", "colab",
    "--manifest", "/content/atl_a1/queue_a1.json",
    "--lock", "/content/atl_a1/encoder_lock.json",
    "--parity", "/content/atl_a1/parity_ref_64.npz",
    "--out-dir", "/content/atl_a1/out",
    "--inbox-dir", "/content/atl_a1/inbox",
    "--scratch-dir", "/content/atl_a1/scratch",
]
logf = open("/content/atl_a1/worker.log", "w")
p = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True, env=env)
print("WORKER_PID:", p.pid)
""",
            timeout=60,
        )

        # Wait up to 6 min for torch.compile warmup + parity gate
        t_wait0 = time.monotonic()
        ready = False
        while time.monotonic() - t_wait0 < 360:
            out = colab_exec_py(
                session,
                """
import os
ready = os.path.exists("/content/atl_a1/inbox/WORKER_READY")
tail = open("/content/atl_a1/worker.log").read()[-1200:] if os.path.exists("/content/atl_a1/worker.log") else ""
print("READY:" + ("1" if ready else "0"))
print(tail)
""",
                timeout=60,
            )
            if "READY:1" in out:
                ready = True
                print("[3/4] Colab worker READY & parity gate PASSED!", flush=True)
                break
            if "PARITY GATE FAILED" in out or "Traceback" in out:
                raise RuntimeError(f"Colab worker failed during startup:\n{out}")
            time.sleep(10)
        if not ready:
            raise RuntimeError("Timed out waiting for Colab worker warmup!")

        print("[4/4] Starting pipelined shard loop (GPU compute + streaming verified download)...", flush=True)

        def submit_shard(sid: int) -> None:
            colab_exec_py(session, f"open('/content/atl_a1/inbox/{sid:06d}.req', 'w').write('1')", timeout=60)

        def poll_shard(sid: int) -> str:
            out = colab_exec_py(
                session,
                f"""
import os
if os.path.exists('/content/atl_a1/out/shard_{sid:06d}.ready'):
    print('STATE:READY')
elif os.path.exists('/content/atl_a1/out/shard_{sid:06d}.err'):
    print('STATE:ERR:' + open('/content/atl_a1/out/shard_{sid:06d}.err').read()[:400])
else:
    print('STATE:RUNNING')
""",
                timeout=60,
            )
            for line in out.splitlines():
                if line.startswith("STATE:"):
                    return line
            return "STATE:RUNNING"

        def cleanup_remote_shard(sid: int) -> None:
            colab_exec_py(
                session,
                f"""
import os, shutil
shutil.rmtree('/content/atl_a1/out/shard_{sid:06d}', ignore_errors=True)
for p in ['/content/atl_a1/out/shard_{sid:06d}.ready', '/content/atl_a1/out/shard_{sid:06d}.err']:
    if os.path.exists(p): os.unlink(p)
""",
                timeout=60,
            )

        def budget_ok() -> bool:
            if STOP_REQUESTED or pause_colab.exists():
                return False
            if args.n_shards > 0 and (done_count + len(leased_sids)) >= args.n_shards:
                return False
            bal_now, _ = get_cu_balance()
            if bal_start is not None and bal_now is not None:
                spent = bal_start - bal_now
                if spent >= args.max_cus:
                    print(f"[budget] Reached --max-cus ({spent:.2f} >= {args.max_cus:.2f} CUs) — stopping cleanly!", flush=True)
                    return False
                if bal_now <= args.min_balance_cus:
                    print(f"[budget] Balance ({bal_now:.2f}) <= --min-balance-cus ({args.min_balance_cus:.2f}) — stopping cleanly!", flush=True)
                    return False
            return True

        # Prime first shard
        consec_err = 0
        cur_sid = claim_next_shard(db_path, owner, order=args.order) if budget_ok() else None
        if cur_sid is not None:
            leased_sids.append(cur_sid)
            submit_shard(cur_sid)
            print(f"  [queued -> Colab] shard_{cur_sid:06d}", flush=True)

        while cur_sid is not None:
            # Wait for cur_sid to finish on Colab GPU (retry transient poll blips so we NEVER drop a healthy A100!)
            shard_failed = False
            poll_errs = 0
            while True:
                heartbeat_shards(db_path, leased_sids, owner)
                try:
                    st = poll_shard(cur_sid)
                    poll_errs = 0
                except Exception as pe:
                    poll_errs += 1
                    print(f"  [poll retry {poll_errs}/4] shard_{cur_sid:06d}: {pe}", flush=True)
                    if poll_errs >= 4:
                        raise
                    time.sleep(10)
                    continue
                if st == "STATE:READY":
                    break
                if st.startswith("STATE:ERR:"):
                    print(f"  [shard ERR on Colab — keeping A100 alive!] shard_{cur_sid:06d}: {st}", flush=True)
                    shard_failed = True
                    break
                time.sleep(15)

            # Immediately queue NEXT shard on Colab GPU BEFORE downloading cur_sid (full GPU/network overlap!)
            next_sid = None
            if budget_ok():
                next_sid = claim_next_shard(db_path, owner, order=args.order)
                if next_sid is not None:
                    leased_sids.append(next_sid)
                    try:
                        submit_shard(next_sid)
                        print(f"  [pipelined -> Colab] shard_{next_sid:06d} running while handling shard_{cur_sid:06d}...", flush=True)
                    except Exception as se:
                        print(f"  [submit_shard ERR — still downloading finished shard_{cur_sid:06d} first!] {se}", flush=True)
                        release_shards(db_path, [next_sid], owner, err=f"submit_err: {se}")
                        leased_sids.remove(next_sid)
                        next_sid = None

            if shard_failed:
                release_shards(db_path, [cur_sid], owner, err="colab_shard_err")
                if cur_sid in leased_sids:
                    leased_sids.remove(cur_sid)
                try:
                    cleanup_remote_shard(cur_sid)
                except Exception:
                    pass
                consec_err += 1
                if consec_err >= 3:
                    raise RuntimeError("3 consecutive shard failures on Colab — recycling VM")
                cur_sid = next_sid
                continue

            # Download cur_sid to local .tmp on target volume, verify SHA-256, commit atomically, cleanup remote!
            td0 = time.monotonic()
            final_dir, symlink_target = resolve_shard_target_dir(shards_dir, cur_sid, args.archive_dir)
            tmp_local = final_dir.parent / f".tmp_colab_{cur_sid:06d}_{os.getpid()}"
            try:
                shutil.rmtree(tmp_local, ignore_errors=True)
                tmp_local.mkdir(parents=True, exist_ok=True)
                remote_base = f"content/atl_a1/out/shard_{cur_sid:06d}"
                for fname in ["manifest.json", "vec_scale.f16", "meta.parquet", "vec_i8.bin"]:
                    download_remote_file(session, f"{remote_base}/{fname}", tmp_local / fname, allow_chunk_fallback=(fname == "vec_i8.bin"))

                manifest = verify_and_commit_shard(tmp_local, final_dir, cur_sid, symlink_target=symlink_target)
                mark_done(db_path, manifest, owner)
                if cur_sid in leased_sids:
                    leased_sids.remove(cur_sid)
                done_count += 1
                done_docs += int(manifest["rows"])
                consec_err = 0
                cleanup_remote_shard(cur_sid)

                bal_now, rate_now = get_cu_balance()
                spent = (bal_start - bal_now) if (bal_start is not None and bal_now is not None) else 0.0
                print(
                    f"  [COMMITTED shard_{cur_sid:06d}] {manifest['rows']:,} rows | gpu={manifest['gpu_docs_per_s']:,.0f} docs/s | "
                    f"dl_back={time.monotonic() - td0:.1f}s | session={done_count} shards, ~{spent:.2f} CUs spent (bal={bal_now})",
                    flush=True,
                )
            except Exception as de:
                print(f"  [download/verify ERR — keeping A100 alive!] shard_{cur_sid:06d}: {de}", flush=True)
                shutil.rmtree(tmp_local, ignore_errors=True)
                release_shards(db_path, [cur_sid], owner, err=f"download_err: {de}")
                if cur_sid in leased_sids:
                    leased_sids.remove(cur_sid)
                try:
                    cleanup_remote_shard(cur_sid)
                except Exception:
                    pass
                consec_err += 1
                if consec_err >= 3:
                    raise
            cur_sid = next_sid

    finally:
        if leased_sids:
            print(f"[cleanup] Releasing {len(leased_sids)} unfinished shard lease(s) back to pending: {leased_sids}", flush=True)
            release_shards(db_path, leased_sids, owner, err="colab_session_ended")
        if vm_started:
            print(f"[cleanup] Stopping Colab session `{session}`...", flush=True)
            try:
                run_colab(["stop", "-s", session], check=False, timeout=120)
            except Exception as e:
                print(f"WARNING: colab stop failed ({e}) — check `colab --auth adc sessions`!", flush=True)

        bal_end, _ = get_cu_balance()
        cus_spent = round((bal_start - bal_end), 3) if (bal_start is not None and bal_end is not None) else 0.0
        conn = sqlite3.connect(str(db_path), timeout=30.0)
        conn.execute(
            "UPDATE runs SET ended_at = ?, shards_done = ?, docs_done = ?, cus_spent = ? WHERE run_id = ?",
            (time.time(), done_count, done_docs, cus_spent, owner),
        )
        conn.commit()
        conn.close()
        print(
            f"=== Colab Driver Done: {done_count} shards ({done_docs:,} docs) in {(time.monotonic() - t_session0)/60:.1f}m | "
            f"CUs spent={cus_spent:.2f} (bal={bal_end}) ===",
            flush=True,
        )


if __name__ == "__main__":
    main()
