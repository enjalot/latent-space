#!/home/enjalot/code/latent-basemap/.venv/bin/python
"""atlctl — Operator CLI for pausing, resuming, monitoring, and bursting Atlantic-CC Rung A1 across gsv & Colab A100!

Usage:
  atlctl status                         # Live progress, throughput, ETA, leases, GPU & disk usage
  atlctl pause                          # Graceful pause (finishes current ~2m shard cleanly, frees RTX 5090)
  atlctl pause --now                    # Instant GPU release (<1s; drops only in-flight tmp, shard returns to pending)
  atlctl resume                         # Clear PAUSE flag and start/resume local gsv RTX 5090 systemd service
  atlctl colab --gpu A100 --max-cus 15  # Burst/move work to Colab A100 (safe while gsv is paused OR running!)
  atlctl verify                         # Reconcile committed shards on disk with state.sqlite & check integrity
  atlctl logs [-n 40] [-f]              # View gsv worker logs
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

WORK_DIR = Path("/data/atlantic-cc/rung_a1")
DB_PATH = WORK_DIR / "state.sqlite"
SHARDS_DIR = WORK_DIR / "shards"
PAUSE_FLAG = WORK_DIR / "PAUSE"
LOG_FILE = WORK_DIR / "logs/gsv_worker.log"
SERVICE_NAME = "atlantic-a1-embed.service"
COLAB_DRIVER = Path("/home/enjalot/code/latent-hunt-lab-text2d/pipeline/scale/atlantic_cc/rung_a1_colab.py")
VENV_PY = Path("/home/enjalot/code/latent-basemap/.venv/bin/python")


def systemctl_user(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, check=check)


def cmd_status(_args) -> None:
    if not DB_PATH.exists():
        print(f"Not initialized: {DB_PATH} does not exist.")
        return

    svc = systemctl_user("is-active", SERVICE_NAME)
    svc_state = (svc.stdout or svc.stderr or "unknown").strip()
    paused = PAUSE_FLAG.exists()

    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    rows = conn.execute(
        "SELECT status, COUNT(*), COALESCE(SUM(actual_rows), 0), COALESCE(SUM(est_rows), 0), "
        "COALESCE(SUM(vec_bytes), 0), COALESCE(SUM(meta_bytes), 0) FROM shards GROUP BY status"
    ).fetchall()
    by_st = {r[0]: r for r in rows}

    done_n = by_st.get("done", (0, 0, 0, 0, 0, 0))[1]
    done_docs = by_st.get("done", (0, 0, 0, 0, 0, 0))[2]
    done_vec_b = by_st.get("done", (0, 0, 0, 0, 0, 0))[4]
    done_meta_b = by_st.get("done", (0, 0, 0, 0, 0, 0))[5]

    leased_n = by_st.get("leased", (0, 0, 0, 0, 0, 0))[1]
    pending_n = by_st.get("pending", (0, 0, 0, 0, 0, 0))[1]
    pending_est = by_st.get("pending", (0, 0, 0, 0, 0, 0))[3] + by_st.get("leased", (0, 0, 0, 0, 0, 0))[3]
    failed_n = by_st.get("failed", (0, 0, 0, 0, 0, 0))[1]
    total_n = done_n + leased_n + pending_n + failed_n
    total_est = sum(r[3] for r in rows)

    recent = conn.execute(
        "SELECT shard_id, split, crawl, owner, actual_rows, elapsed_s, docs_per_s "
        "FROM shards WHERE status='done' ORDER BY finished_at DESC LIMIT 10"
    ).fetchall()
    active_leases = conn.execute(
        "SELECT shard_id, split, crawl, owner, leased_at, heartbeat_at FROM shards WHERE status='leased' ORDER BY shard_id"
    ).fetchall()
    by_owner = conn.execute(
        "SELECT owner, COUNT(*), COALESCE(SUM(actual_rows), 0), AVG(docs_per_s) "
        "FROM shards WHERE status='done' GROUP BY owner"
    ).fetchall()
    conn.close()

    pct = (100.0 * done_n / total_n) if total_n else 0.0
    print("=" * 72)
    print(f"Atlantic-CC Rung A1 Status  |  gsv service: {svc_state}  |  PAUSE flag: {'YES' if paused else 'no'}")
    print("=" * 72)
    print(f"Shards   : {done_n}/{total_n} done ({pct:.1f}%) | leased={leased_n} | pending={pending_n} | failed={failed_n}")
    print(f"Docs     : {done_docs:,} committed / ~{total_est:,} est total (~{pending_est:,} remaining)")
    print(f"Storage  : {(done_vec_b + done_meta_b)/1e9:.2f} GB on disk (vec={done_vec_b/1e9:.2f} GB, meta={done_meta_b/1e9:.2f} GB)")

    if recent:
        avg_dps = sum(r[6] for r in recent if r[6]) / max(len([r for r in recent if r[6]]), 1)
        eta_gsv_h = (pending_est / max(avg_dps, 1.0)) / 3600.0
        eta_a100_h = (pending_est / 2832.0) / 3600.0
        est_a100_cus = eta_a100_h * 9.59
        print(f"Speed    : {avg_dps:,.0f} e2e docs/s (last {len(recent)} shards)")
        print(f"ETA      : ~{eta_gsv_h:.1f} h on gsv ($0)  |  ~{eta_a100_h:.1f} h on 1x Colab A100 (~{est_a100_cus:.1f} CUs)")
    else:
        eta_gsv_h = (pending_est / 2600.0) / 3600.0
        eta_a100_h = (pending_est / 2832.0) / 3600.0
        print(f"ETA est  : ~{eta_gsv_h:.1f} h on gsv ($0)  |  ~{eta_a100_h:.1f} h on 1x Colab A100 (~{eta_a100_h * 9.59:.1f} CUs)")

    if by_owner:
        print("\nCompleted by worker:")
        for own, cnt, docs, dps in by_owner:
            print(f"  - {own:28s}: {cnt:3d} shards | {docs:11,d} docs | avg {dps or 0:,.0f} docs/s")

    if active_leases:
        now = time.time()
        print("\nActive leases:")
        for sid, sp, cr, own, lat, hat in active_leases:
            age = int(now - (lat or now))
            hb = int(now - (hat or lat or now))
            print(f"  - shard_{sid:06d} ({sp:12s} {cr}) owner={own} age={age}s hb={hb}s ago")

    if recent:
        print("\nMost recent completed shards:")
        for sid, sp, cr, own, rows_n, el, dps in recent[:5]:
            print(f"  - shard_{sid:06d} [{cr:24s}] {rows_n:7,d} rows | {el:5.1f}s | {dps:6,.0f} docs/s | {own}")


def cmd_pause(args) -> None:
    PAUSE_FLAG.write_text(f"paused_utc={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n")
    print(f"Created pause sentinel: {PAUSE_FLAG}")

    svc = systemctl_user("is-active", SERVICE_NAME)
    if (svc.stdout or "").strip() != "active":
        print(f"Service `{SERVICE_NAME}` is already inactive.")
        return

    if args.now:
        print(f"Force-stopping `{SERVICE_NAME}` immediately (GPU freed in <1s)...")
        systemctl_user("kill", "-s", "SIGKILL", SERVICE_NAME)
        time.sleep(1.0)
        systemctl_user("stop", SERVICE_NAME)
        # Release any gsv-5090 leases immediately back to pending & clean .tmp_shard_*
        conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
        cur = conn.execute(
            "UPDATE shards SET status='pending', owner=NULL, leased_at=NULL, heartbeat_at=NULL "
            "WHERE status='leased' AND owner LIKE 'gsv%'"
        )
        conn.commit()
        conn.close()
        cleaned = 0
        for p in SHARDS_DIR.glob(".tmp_shard_*"):
            shutil.rmtree(p, ignore_errors=True)
            cleaned += 1
        print(f"Stopped immediately. Released {cur.rowcount} in-flight lease(s) to pending, cleaned {cleaned} tmp dir(s).")
    else:
        print(f"Sending graceful stop to `{SERVICE_NAME}` (finishing current ~2m shard cleanly; use `atlctl pause --now` to abort immediately)...")
        r = systemctl_user("stop", SERVICE_NAME)
        if r.returncode != 0:
            print("Warning:", r.stderr.strip())
        print("Paused cleanly! RTX 5090 is free.")


def cmd_resume(_args) -> None:
    if PAUSE_FLAG.exists():
        PAUSE_FLAG.unlink()
        print(f"Removed pause sentinel: {PAUSE_FLAG}")
    reconcile_disk_and_db(quiet=True)
    # Reclaim any stale gsv leases immediately before starting
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    cur = conn.execute(
        "UPDATE shards SET status='pending', owner=NULL, leased_at=NULL, heartbeat_at=NULL "
        "WHERE status='leased' AND owner LIKE 'gsv%'"
    )
    conn.commit()
    conn.close()
    if cur.rowcount:
        print(f"Reclaimed {cur.rowcount} stale gsv lease(s) to pending.")
    r = systemctl_user("start", SERVICE_NAME)
    if r.returncode != 0:
        print("ERROR starting service:", r.stderr.strip())
        sys.exit(r.returncode)
    time.sleep(1.0)
    st = (systemctl_user("is-active", SERVICE_NAME).stdout or "").strip()
    print(f"Resumed `{SERVICE_NAME}` (state={st}). Watch progress with `atlctl status` or `atlctl logs -f`.")


def reconcile_disk_and_db(quiet: bool = False) -> dict[str, int]:
    """Scan shards/shard_NNNNNN/manifest.json on disk and ensure state.sqlite matches."""
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    recovered = 0
    verified = 0
    corrupt = 0
    for d in sorted(SHARDS_DIR.glob("shard_*")):
        mp = d / "manifest.json"
        if not mp.exists():
            continue
        try:
            m = json.loads(mp.read_text())
            sid = int(m["shard_id"])
            rows = int(m["rows"])
            dim = int(m["dim"])
            vp = d / "vec_i8.bin"
            sp = d / "vec_scale.f16"
            pp = d / "meta.parquet"
            if vp.stat().st_size != rows * dim or sp.stat().st_size != rows * 2 or not pp.exists():
                corrupt += 1
                if not quiet:
                    print(f"  [CORRUPT] {d}: size mismatch!")
                continue
            verified += 1
            cur_st = conn.execute("SELECT status FROM shards WHERE shard_id=?", (sid,)).fetchone()
            if cur_st and cur_st[0] != "done":
                conn.execute(
                    """
                    UPDATE shards
                    SET status='done', owner=COALESCE(owner, 'disk-reconcile'), finished_at=COALESCE(finished_at, ?),
                        actual_rows=?, elapsed_s=?, docs_per_s=?, vec_bytes=?, meta_bytes=?, vec_sha256=?
                    WHERE shard_id=?
                    """,
                    (
                        time.time(), rows, float(m.get("elapsed_s", 0)), float(m.get("e2e_docs_per_s", 0)),
                        int(m["vec_bytes"]), int(m["meta_bytes"]), m["vec_sha256"], sid,
                    ),
                )
                recovered += 1
        except Exception as e:
            corrupt += 1
            if not quiet:
                print(f"  [ERR] {d}: {e}")
    conn.commit()
    conn.close()
    if not quiet:
        print(f"Verified {verified} committed shards on disk (recovered_to_db={recovered}, corrupt={corrupt}).")
    return {"verified": verified, "recovered": recovered, "corrupt": corrupt}


def cmd_verify(_args) -> None:
    reconcile_disk_and_db(quiet=False)


def cmd_colab(args) -> None:
    cmd = [
        str(VENV_PY), str(COLAB_DRIVER),
        "--work-dir", str(WORK_DIR),
        "--gpu", args.gpu,
        "--max-cus", str(args.max_cus),
        "--n-shards", str(args.n_shards),
        "--order", args.order,
    ]
    if args.session:
        cmd += ["--session", args.session]
    os.execv(str(VENV_PY), cmd)


def cmd_logs(args) -> None:
    if not LOG_FILE.exists():
        print(f"No log file yet at {LOG_FILE}")
        return
    cmd = ["tail", "-n", str(args.lines)]
    if args.follow:
        cmd.append("-f")
    cmd.append(str(LOG_FILE))
    os.execvp("tail", cmd)


def main() -> None:
    ap = argparse.ArgumentParser(prog="atlctl", description="Atlantic-CC Rung A1 pause/resume & Colab burst control")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show progress, throughput, ETA, leases, and service state")

    p_pause = sub.add_parser("pause", help="Gracefully pause local gsv worker (frees RTX 5090)")
    p_pause.add_argument("--now", action="store_true", help="Kill immediately (<1s) instead of waiting for current shard")

    sub.add_parser("resume", help="Remove PAUSE flag and start/resume local gsv worker")
    sub.add_parser("verify", help="Verify committed shards on disk and reconcile with state.sqlite")

    p_colab = sub.add_parser("colab", help="Run Colab A100/L4/H100 worker pulling from the same queue")
    p_colab.add_argument("--gpu", choices=["A100", "L4", "H100"], default="A100")
    p_colab.add_argument("--n-shards", type=int, default=0, help="Max shards to run (0 = until --max-cus or done)")
    p_colab.add_argument("--max-cus", type=float, default=15.0, help="Hard Colab CU budget cap")
    p_colab.add_argument("--order", choices=["desc", "asc"], default="desc")
    p_colab.add_argument("--session", type=str, default="")

    p_logs = sub.add_parser("logs", help="View local gsv worker logs")
    p_logs.add_argument("-n", "--lines", type=int, default=40)
    p_logs.add_argument("-f", "--follow", action="store_true")

    args = ap.parse_args()
    {
        "status": cmd_status,
        "pause": cmd_pause,
        "resume": cmd_resume,
        "verify": cmd_verify,
        "colab": cmd_colab,
        "logs": cmd_logs,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
