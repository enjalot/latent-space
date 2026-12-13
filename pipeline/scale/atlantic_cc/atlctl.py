#!/home/enjalot/code/latent-basemap/.venv/bin/python
"""atlctl — Operator CLI for pausing, resuming, monitoring, and bursting Atlantic-CC (A1 -> A2 -> A3) across gsv & Colab A100!

Usage:
  atlctl status                          # Per-rung progress (A1/A2/A3), both services, throughput, ETAs, leases & disk
  atlctl pause                           # Gracefully pause local gsv RTX 5090 (Colab keeps running)
  atlctl pause --now                     # Instant GPU release on gsv (<1s)
  atlctl pause --colab                   # Gracefully stop Colab A100 VM and set PAUSE_COLAB (gsv keeps running)
  atlctl pause --all                     # Gracefully pause BOTH gsv and Colab A100
  atlctl resume                          # Resume local gsv RTX 5090
  atlctl resume --colab                  # Resume supervised Colab A100 service
  atlctl resume --all                    # Resume BOTH gsv and Colab A100
  atlctl verify                          # Reconcile committed shards on disk/archive with state.sqlite
  atlctl logs [-n 40] [-f] [--colab]     # View gsv or Colab driver logs
  atlctl colab [--gpu A100 --max-cus 50] # Run one-off interactive Colab worker in foreground
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

WORK_DIR = Path("/data/atlantic-cc/rung_a1")
ARCHIVE_DIR = Path("/archive/datasets/atlantic-cc-v1/shards")
DB_PATH = WORK_DIR / "state.sqlite"
SHARDS_DIR = WORK_DIR / "shards"
PAUSE_GSV = WORK_DIR / "PAUSE"
PAUSE_COLAB = WORK_DIR / "PAUSE_COLAB"
LOG_GSV = WORK_DIR / "logs/gsv_worker.log"
LOG_COLAB = WORK_DIR / "logs/colab_a100.log"
SVC_GSV = "atlantic-a1-embed.service"
SVC_COLAB = "atlantic-a1-colab.service"
COLAB_DRIVER = Path("/home/enjalot/code/latent-hunt-lab-text2d/pipeline/scale/atlantic_cc/rung_a1_colab.py")
HF_EXPORTER = Path("/home/enjalot/code/latent-hunt-lab-text2d/pipeline/scale/atlantic_cc/rung_export_hf.py")
VENV_PY = Path("/home/enjalot/code/latent-basemap/.venv/bin/python")


def systemctl_user(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, check=check)


def get_colab_usage_short() -> str:
    try:
        r = subprocess.run(["colab", "--auth", "adc", "usage"], capture_output=True, text=True, timeout=15)
        txt = (r.stdout or "") + "\n" + (r.stderr or "")
        mb = re.search(r"Current balance:\s*([0-9.]+)", txt)
        mr = re.search(r"Usage rate:\s*([0-9.]+)/hr", txt)
        ma = re.search(r"Active assignments:\s*(\d+)", txt)
        if mb:
            return f"{float(mb.group(1)):.2f} CUs | rate={mr.group(1) if mr else '?'}/hr | VMs={ma.group(1) if ma else '?'}"
    except Exception:
        pass
    return "unavailable"


def cmd_status(_args) -> None:
    if not DB_PATH.exists():
        print(f"Not initialized: {DB_PATH} does not exist.")
        return

    st_gsv = (systemctl_user("is-active", SVC_GSV).stdout or "inactive").strip()
    st_colab = (systemctl_user("is-active", SVC_COLAB).stdout or "inactive").strip()
    p_gsv = PAUSE_GSV.exists()
    p_colab = PAUSE_COLAB.exists()

    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    rung_rows = conn.execute(
        """
        SELECT rung,
               COUNT(*),
               SUM(CASE WHEN status='done' THEN 1 ELSE 0 END),
               SUM(CASE WHEN status='leased' THEN 1 ELSE 0 END),
               SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END),
               COALESCE(SUM(CASE WHEN status='done' THEN actual_rows ELSE 0 END), 0),
               COALESCE(SUM(CASE WHEN status!='done' THEN est_rows ELSE 0 END), 0),
               COALESCE(SUM(CASE WHEN status='done' THEN vec_bytes + meta_bytes ELSE 0 END), 0)
        FROM shards
        GROUP BY rung
        ORDER BY CASE rung WHEN 'A1' THEN 1 WHEN 'A2' THEN 2 WHEN 'A3' THEN 3 ELSE 4 END
        """
    ).fetchall()

    recent_by_worker = conn.execute(
        """
        SELECT CASE WHEN owner LIKE 'colab%' THEN 'colab' ELSE 'gsv' END AS grp,
               AVG(docs_per_s)
        FROM (
            SELECT owner, docs_per_s, finished_at
            FROM shards WHERE status='done' AND docs_per_s > 0
            ORDER BY finished_at DESC LIMIT 20
        )
        GROUP BY grp
        """
    ).fetchall()
    w_dps = {r[0]: float(r[1]) for r in recent_by_worker}

    active_leases = conn.execute(
        "SELECT shard_id, rung, split, crawl, owner, leased_at, heartbeat_at FROM shards WHERE status='leased' ORDER BY shard_id"
    ).fetchall()
    by_owner = conn.execute(
        """
        SELECT CASE WHEN owner LIKE 'colab%' THEN 'colab-a100' ELSE owner END AS grp,
               COUNT(*), COALESCE(SUM(actual_rows), 0), AVG(docs_per_s)
        FROM shards WHERE status='done' GROUP BY grp
        """
    ).fetchall()
    recent = conn.execute(
        "SELECT shard_id, rung, crawl, owner, actual_rows, elapsed_s, docs_per_s "
        "FROM shards WHERE status='done' ORDER BY finished_at DESC LIMIT 6"
    ).fetchall()
    conn.close()

    gsv_dps = w_dps.get("gsv", 2380.0) if st_gsv == "active" else 0.0
    colab_dps = w_dps.get("colab", 2700.0) if st_colab == "active" else 0.0
    comb_dps = gsv_dps + colab_dps

    print("=" * 78)
    print(f"Atlantic-CC A1->A3  |  gsv: {st_gsv} (pause={'Y' if p_gsv else 'n'})  |  colab-a100: {st_colab} (pause={'Y' if p_colab else 'n'})")
    print(f"Colab Account       |  {get_colab_usage_short()}")
    print("=" * 78)
    print(f"{'Rung':5s} {'Shards':>11s} {'Done%':>6s} {'Committed Docs':>15s} {'Rem Est Docs':>14s} {'Disk':>8s} {'ETA':>8s}")
    tot_all = tot_done = tot_docs = tot_rem = tot_bytes = 0
    cum_rem = 0
    for rung, n_all, n_done, n_leased, n_pend, docs_done, rem_est, n_bytes in rung_rows:
        tot_all += n_all
        tot_done += n_done
        tot_docs += docs_done
        tot_rem += rem_est
        tot_bytes += n_bytes
        cum_rem += rem_est
        pct = 100.0 * n_done / max(n_all, 1)
        eta_s = f"{(cum_rem / comb_dps) / 3600:.1f}h" if (comb_dps > 0 and cum_rem > 0) else ("DONE" if rem_est == 0 else "paused")
        print(f"{rung:5s} {n_done:4d}/{n_all:<6d} {pct:5.1f}% {docs_done:15,d} {rem_est:14,d} {n_bytes/1e9:6.1f}GB {eta_s:>8s}")
    print("-" * 78)
    tot_pct = 100.0 * tot_done / max(tot_all, 1)
    eta_tot = f"{(tot_rem / comb_dps) / 3600:.1f}h" if (comb_dps > 0 and tot_rem > 0) else ("DONE" if tot_rem == 0 else "paused")
    print(f"{'TOTAL':5s} {tot_done:4d}/{tot_all:<6d} {tot_pct:5.1f}% {tot_docs:15,d} {tot_rem:14,d} {tot_bytes/1e9:6.1f}GB {eta_tot:>8s}")

    free_data = shutil.disk_usage("/data").free / 1e9
    free_arch = shutil.disk_usage("/archive").free / 1e12 if Path("/archive").exists() else 0.0
    print(f"\nCombined rate: ~{comb_dps:,.0f} docs/s (gsv={gsv_dps:,.0f} + colab={colab_dps:,.0f}) | Free: /data={free_data:.0f}GB, /archive={free_arch:.1f}TB")

    if by_owner:
        print("\nCompleted by worker:")
        for own, cnt, docs, dps in by_owner:
            print(f"  - {own:18s}: {cnt:4d} shards | {docs:12,d} docs | avg {dps or 0:,.0f} docs/s")

    if active_leases:
        now = time.time()
        print("\nActive leases:")
        for sid, rung, sp, cr, own, lat, hat in active_leases:
            age = int(now - (lat or now))
            hb = int(now - (hat or lat or now))
            print(f"  - shard_{sid:06d} [{rung}] ({cr}) owner={own} age={age}s hb={hb}s ago")

    if recent:
        print("\nRecent committed shards:")
        for sid, rung, cr, own, rows_n, el, dps in recent:
            short_own = "colab-a100" if str(own).startswith("colab") else str(own)
            print(f"  - shard_{sid:06d} [{rung} {cr:22s}] {rows_n:7,d} rows | {el:5.1f}s | {dps:5,.0f} docs/s | {short_own}")


def pause_gsv(now_flag: bool) -> None:
    PAUSE_GSV.write_text(f"paused_utc={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n")
    st = (systemctl_user("is-active", SVC_GSV).stdout or "").strip()
    if st != "active":
        print(f"[gsv] Already inactive (PAUSE sentinel set).")
        return
    if now_flag:
        print("[gsv] Force-stopping immediately (RTX 5090 freed in <1s)...")
        systemctl_user("kill", "-s", "SIGKILL", SVC_GSV)
        time.sleep(1.0)
        systemctl_user("stop", SVC_GSV)
        conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
        cur = conn.execute(
            "UPDATE shards SET status='pending', owner=NULL, leased_at=NULL, heartbeat_at=NULL "
            "WHERE status='leased' AND owner LIKE 'gsv%'"
        )
        conn.commit()
        conn.close()
        for base in [SHARDS_DIR, ARCHIVE_DIR]:
            if base.exists():
                for p in base.glob(".tmp_shard_*"):
                    shutil.rmtree(p, ignore_errors=True)
        print(f"[gsv] Stopped immediately (released {cur.rowcount} lease(s)).")
    else:
        print("[gsv] Graceful stop requested (finishing current ~2m shard cleanly)...")
        systemctl_user("stop", SVC_GSV)
        print("[gsv] Paused cleanly! RTX 5090 is free.")


def pause_colab() -> None:
    PAUSE_COLAB.write_text(f"paused_utc={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n")
    st = (systemctl_user("is-active", SVC_COLAB).stdout or "").strip()
    if st != "active":
        print("[colab] Already inactive (PAUSE_COLAB sentinel set).")
        return
    print("[colab] Graceful stop requested (finishing current download, releasing leases & stopping A100 VM)...")
    systemctl_user("stop", SVC_COLAB)
    print("[colab] Stopped cleanly! A100 VM released.")


def cmd_pause(args) -> None:
    if args.all:
        pause_gsv(args.now)
        pause_colab()
    elif args.colab:
        pause_colab()
    else:
        pause_gsv(args.now)


def resume_gsv() -> None:
    if PAUSE_GSV.exists():
        PAUSE_GSV.unlink()
    reconcile_disk_and_db(quiet=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.execute(
        "UPDATE shards SET status='pending', owner=NULL, leased_at=NULL, heartbeat_at=NULL "
        "WHERE status='leased' AND owner LIKE 'gsv%'"
    )
    conn.commit()
    conn.close()
    r = systemctl_user("start", SVC_GSV)
    if r.returncode != 0:
        print("[gsv] ERROR starting:", r.stderr.strip())
        sys.exit(r.returncode)
    time.sleep(1.0)
    print(f"[gsv] Resumed `{SVC_GSV}` (state={(systemctl_user('is-active', SVC_GSV).stdout or '').strip()}).")


def resume_colab() -> None:
    if PAUSE_COLAB.exists():
        PAUSE_COLAB.unlink()
    reconcile_disk_and_db(quiet=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.execute(
        "UPDATE shards SET status='pending', owner=NULL, leased_at=NULL, heartbeat_at=NULL "
        "WHERE status='leased' AND owner LIKE 'colab%'"
    )
    conn.commit()
    conn.close()
    r = systemctl_user("start", SVC_COLAB)
    if r.returncode != 0:
        print("[colab] ERROR starting:", r.stderr.strip())
        sys.exit(r.returncode)
    time.sleep(1.0)
    print(f"[colab] Resumed `{SVC_COLAB}` (state={(systemctl_user('is-active', SVC_COLAB).stdout or '').strip()}).")


def cmd_resume(args) -> None:
    if args.all:
        resume_gsv()
        resume_colab()
    elif args.colab:
        resume_colab()
    else:
        resume_gsv()


def reconcile_disk_and_db(quiet: bool = False) -> dict[str, int]:
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    recovered = verified = corrupt = 0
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
        print(f"Verified {verified} committed shards on disk/archive (recovered_to_db={recovered}, corrupt={corrupt}).")
    return {"verified": verified, "recovered": recovered, "corrupt": corrupt}


def cmd_verify(_args) -> None:
    reconcile_disk_and_db(quiet=False)


def cmd_colab(args) -> None:
    cmd = [
        str(VENV_PY), str(COLAB_DRIVER),
        "--work-dir", str(WORK_DIR),
        "--archive-dir", str(ARCHIVE_DIR),
        "--gpu", args.gpu,
        "--max-cus", str(args.max_cus),
        "--min-balance-cus", str(args.min_balance_cus),
        "--n-shards", str(args.n_shards),
        "--order", args.order,
    ]
    if args.session:
        cmd += ["--session", args.session]
    os.execv(str(VENV_PY), cmd)


def cmd_export_hf(args) -> None:
    cmd = [
        str(VENV_PY), str(HF_EXPORTER),
        "--work-dir", str(WORK_DIR),
        "--out-dir", str(args.out_dir),
        "--rungs", args.rungs,
        "--workers", str(args.workers),
    ]
    if args.shard_ids:
        cmd += ["--shard-ids", args.shard_ids]
    if args.include_snippet:
        cmd.append("--include-snippet")
    if args.allow_partial:
        cmd.append("--allow-partial")
    os.execv(str(VENV_PY), cmd)


def cmd_logs(args) -> None:
    lf = LOG_COLAB if args.colab else LOG_GSV
    if not lf.exists():
        print(f"No log file yet at {lf}")
        return
    cmd = ["tail", "-n", str(args.lines)]
    if args.follow:
        cmd.append("-f")
    cmd.append(str(lf))
    os.execvp("tail", cmd)


def main() -> None:
    ap = argparse.ArgumentParser(prog="atlctl", description="Atlantic-CC A1->A3 pause/resume & Colab A100 control")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show per-rung progress, throughput, ETAs, Colab balance & leases")

    p_pause = sub.add_parser("pause", help="Gracefully pause gsv, Colab, or both")
    p_pause.add_argument("--now", action="store_true", help="Kill gsv immediately (<1s)")
    p_pause.add_argument("--colab", action="store_true", help="Pause Colab A100 service instead of gsv")
    p_pause.add_argument("--all", action="store_true", help="Pause BOTH gsv and Colab A100")

    p_res = sub.add_parser("resume", help="Resume gsv, Colab, or both")
    p_res.add_argument("--colab", action="store_true", help="Resume Colab A100 service instead of gsv")
    p_res.add_argument("--all", action="store_true", help="Resume BOTH gsv and Colab A100")

    sub.add_parser("verify", help="Verify committed shards on disk/archive and reconcile with state.sqlite")

    p_colab = sub.add_parser("colab", help="Run interactive one-off Colab worker in foreground")
    p_colab.add_argument("--gpu", choices=["A100", "L4", "H100"], default="A100")
    p_colab.add_argument("--n-shards", type=int, default=0)
    p_colab.add_argument("--max-cus", type=float, default=700.0)
    p_colab.add_argument("--min-balance-cus", type=float, default=100.0)
    p_colab.add_argument("--order", choices=["desc", "asc"], default="desc")
    p_colab.add_argument("--session", type=str, default="")

    p_exp = sub.add_parser("export-hf", help="Pack committed shards into HF-native Parquet staging folder on /archive")
    p_exp.add_argument("--rungs", type=str, default="A1", help="Comma-separated rungs, e.g. A1 or A1,A2")
    p_exp.add_argument("--out-dir", type=Path, default=Path("/archive/datasets/atlantic-cc-v1/hf_stage"))
    p_exp.add_argument("--workers", type=int, default=4)
    p_exp.add_argument("--shard-ids", type=str, default="")
    p_exp.add_argument("--include-snippet", action="store_true")
    p_exp.add_argument("--allow-partial", action="store_true")

    p_logs = sub.add_parser("logs", help="View gsv or Colab worker logs")
    p_logs.add_argument("-n", "--lines", type=int, default=40)
    p_logs.add_argument("-f", "--follow", action="store_true")
    p_logs.add_argument("--colab", action="store_true", help="View Colab A100 driver logs")

    args = ap.parse_args()
    {
        "status": cmd_status,
        "pause": cmd_pause,
        "resume": cmd_resume,
        "verify": cmd_verify,
        "colab": cmd_colab,
        "export-hf": cmd_export_hf,
        "logs": cmd_logs,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
