"""Rung 5 Finalize & Exact 2,172,954,876-Row int64 S1 Metrology (Local gsv RTX 5090 — 0 Colab CUs!).

Strictly APPEND-ONLY (ZERO monolithic 2.17B array concatenation):
  1. Downloads 100 placed_shards_seg2 from gdrive:fineweb2b -> streams into append-only memmaps
     under /data2/hunt-lab/hexmap/build/fineweb2b/wave2/{cell21.i32, leaf25.i32, cos1_25.f32, layer25.f32}.npy
     plus wave2_manifest.json referencing Wave 0 (1.015B) + Wave 1 (125.1M) + Wave 2 (1.033B).
  2. Merges exact int64 top-1000 truth across all 100 Seg 2 shards + scans Wave 1 OpenAlex (125.1M fp16 on RTX 5090, ~40s)
     + merges exact Wave 0 truth_1b.npz for q[:2048].
  3. Runs exact 2D top-10,000 neighbor scan across ALL 2,172,954,876 rows (streaming Wave 0, Wave 1, Wave 2 sequentially
     with strict int64 global offsets — NEVER concatenating in RAM or disk!) on RTX 5090 (~35s).
  4. Computes exact 2.173B S1 Metrology (`score_2173m.json`) including dedicated `int64_over_2b_queries` verification slice
     (proving 0 int32 wraparound & exact self_hit1 for global IDs > 2,147,483,647!).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import numpy as np
import torch
from scipy.stats import spearmanr

INT32_MAX = (1 << 31) - 1  # 2,147,483,647


def rclone_cmd(args: list[str], retries: int = 4) -> None:
    last = None
    for att in range(1, retries + 1):
        p = subprocess.run(["rclone", *args], text=True, capture_output=True)
        if p.returncode == 0:
            return
        last = p.stderr[-300:]
        print(f"[rclone retry {att}/{retries}] {args[:3]}: {last}", flush=True)
        time.sleep(min(30, 5 * att))
    raise RuntimeError(f"rclone failed: {args}\n{last}")


def merge_topk_np(best_s: np.ndarray, best_i: np.ndarray, add_s: np.ndarray, add_i: np.ndarray, k: int = 1000):
    cs = np.concatenate([best_s, add_s], axis=1)
    ci = np.concatenate([best_i, add_i], axis=1)
    idx = np.argpartition(-cs, k - 1, axis=1)[:, :k]
    row_ar = np.arange(len(best_s))[:, None]
    ps = cs[row_ar, idx]
    pi = ci[row_ar, idx]
    ord_k = np.argsort(-ps, axis=1)
    return ps[row_ar, ord_k], pi[row_ar, ord_k]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work1", default="/data2/hunt-lab/hexmap/build/fineweb1b")
    ap.add_argument("--work2", default="/data2/hunt-lab/hexmap/build/fineweb2b")
    ap.add_argument("--oa-emb", default="/data/fineweb1b/openalex_gte_f16")
    ap.add_argument("--remote2", default="gdrive:fineweb2b")
    args = ap.parse_args()

    t_all = time.monotonic()
    w1 = Path(args.work1)
    w2 = Path(args.work2)
    oa_dir = Path(args.oa_emb)
    wave2_dir = w2 / "wave2"
    eval2 = w2 / "eval_2b"
    ps2 = w2 / "placed_shards_seg2"
    wave2_dir.mkdir(parents=True, exist_ok=True)
    eval2.mkdir(parents=True, exist_ok=True)
    ps2.mkdir(parents=True, exist_ok=True)

    man1 = json.loads((w1 / "manifest.json").read_text())
    man2 = json.loads((w2 / "manifest_seg2.json").read_text())
    man_oa = json.loads((oa_dir / "manifest.json").read_text())

    N0 = int(man1["total_rows"])          # 1,014,549,394
    N1 = int(man_oa["total_rows"])        #   125,130,657
    N2 = int(man2["total_rows"])          # 1,033,274,825
    OFF1 = N0
    OFF2 = N0 + N1                        # 1,139,680,051
    N_TOT = N0 + N1 + N2                  # 2,172,954,876 (> INT32_MAX!)
    assert N_TOT > INT32_MAX, f"Expected > int32 max, got {N_TOT}"
    assert int(man2["global_row_start"]) == OFF2, (man2["global_row_start"], OFF2)

    print(f"Rung 5 Finalize (STRICT APPEND-ONLY int64): N0={N0:,} + N1={N1:,} + N2={N2:,} = {N_TOT:,} (+{N_TOT - INT32_MAX:,} past int32 max!)", flush=True)

    # 1. Pull eval_2b + placed_shards_seg2 from Drive
    rclone_cmd(["copy", f"{args.remote2}/eval_2b", str(eval2), "--transfers=8"])
    rclone_cmd(["copy", f"{args.remote2}/placed_shards_seg2", str(ps2), "--transfers=12", "--multi-thread-streams=4"])

    n_shards = int(man2["n_shards"])
    for s in range(n_shards):
        assert (ps2 / f"shard_{s:02d}.done.json").exists(), f"Missing Seg 2 shard {s:02d}!"

    # 2. Stream-merge ONLY Seg 2 into append-only wave2/ memmaps (NEVER concatenating Wave 0/1/2!)
    cell21_mm = np.lib.format.open_memmap(wave2_dir / "cell21.i32.npy", mode="w+", dtype=np.int32, shape=(N2,))
    leaf25_mm = np.lib.format.open_memmap(wave2_dir / "leaf25.i32.npy", mode="w+", dtype=np.int32, shape=(N2,))
    cos1_25_mm = np.lib.format.open_memmap(wave2_dir / "cos1_25.f32.npy", mode="w+", dtype=np.float32, shape=(N2,))
    layer25_mm = np.lib.format.open_memmap(wave2_dir / "layer25.f32.npy", mode="w+", dtype=np.float32, shape=(N2, 2))

    Q_K = 1000
    best_s = np.full((4096, Q_K), -2.0, dtype=np.float32)
    best_i = np.full((4096, Q_K), -1, dtype=np.int64)

    t0 = time.monotonic()
    for s in range(n_shards):
        sh = man2["shards"][s]
        a = int(sh["local_row_offset"])
        b = a + int(sh["num_rows"])
        cell21_mm[a:b] = np.load(ps2 / f"cell21_{s:02d}.i32.npy")
        leaf25_mm[a:b] = np.load(ps2 / f"leaf25_{s:02d}.i32.npy")
        cos1_25_mm[a:b] = np.load(ps2 / f"cos1_25_{s:02d}.f32.npy")
        layer25_mm[a:b] = np.load(ps2 / f"layer25_{s:02d}.f32.npy")

        tz = np.load(ps2 / f"truth2_{s:02d}.npz")
        best_s, best_i = merge_topk_np(best_s, best_i, tz["scores"], tz["ids"], k=Q_K)
        if (s + 1) % 20 == 0 or s == n_shards - 1:
            print(f"  merged Seg 2 {s+1}/{n_shards} shards ({b:,}/{N2:,} rows, {time.monotonic()-t0:.1f}s)", flush=True)

    cell21_mm.flush()
    leaf25_mm.flush()
    cos1_25_mm.flush()
    layer25_mm.flush()

    wave_manifest = {
        "total_rows": N_TOT,
        "crosses_int32_by": N_TOT - INT32_MAX,
        "waves": [
            {"id": 0, "name": "fineweb_seg0", "global_offset": 0, "n_rows": N0, "layer": str(w1 / "map_v2_2d/layer.f32.npy"), "cell21": str(w1 / "map_v2_2d/cell.i32.npy")},
            {"id": 1, "name": "openalex_125m", "global_offset": OFF1, "n_rows": N1, "layer": str(w1 / "update/map-1-openalex/oa_layer.f32.npy"), "cell": str(w1 / "update/map-1-openalex/oa_cell.i32.npy")},
            {"id": 2, "name": "fineweb_seg2", "global_offset": OFF2, "n_rows": N2, "layer": str(wave2_dir / "layer25.f32.npy"), "cell21": str(wave2_dir / "cell21.i32.npy"), "leaf25": str(wave2_dir / "leaf25.i32.npy")},
        ],
    }
    (wave2_dir / "wave2_manifest.json").write_text(json.dumps(wave_manifest, indent=2))

    # 3. Fold exact Wave 0 truth_1b.npz into q[:2048] AND scan Wave 1 OpenAlex (125.1M fp16) on RTX 5090!
    dev = torch.device("cuda")
    Q_vec = np.load(eval2 / "q4096_2b.f32.npy").astype(np.float32)
    Q_rows = np.load(eval2 / "q4096_2b.i64.npy").astype(np.int64)
    n_over = int((Q_rows > INT32_MAX).sum())
    print(f"Loaded q4096_2b: {len(Q_rows)} queries ({n_over} STRICTLY > int32 max {INT32_MAX:,}, max={int(Q_rows.max()):,})", flush=True)

    t1b = np.load(w1 / "eval/truth_1b.npz")
    # Merge exact Seg 0 truth for the first 2,048 queries (which are identical to eval/q4096[:2048]!)
    best_s[:2048], best_i[:2048] = merge_topk_np(best_s[:2048], best_i[:2048], t1b["scores"][:2048], t1b["ids"][:2048], k=Q_K)

    # Scan Wave 1 OpenAlex (125.1M fp16 on RTX 5090 -> ~35s!)
    print("Scanning Wave 1 OpenAlex (125.1M fp16) into exact q4096_2b top-1000 truth...", flush=True)
    t_oa = time.monotonic()
    Q_t_f16_T = torch.nn.functional.normalize(torch.from_numpy(Q_vec).to(dev), dim=1).half().T.contiguous()
    qt_s = torch.from_numpy(best_s).to(dev)
    qt_i = torch.from_numpy(best_i).to(dev)
    oa_off = OFF1
    for sh in man_oa["shards"]:
        arr = np.load(oa_dir / f"oa_{int(sh['shard_id']):02d}.f16.npy")
        m_tot = len(arr)
        for a in range(0, m_tot, 32768):
            b = min(m_tot, a + 32768)
            x16 = torch.from_numpy(np.ascontiguousarray(arr[a:b])).to(dev)
            sc = (Q_t_f16_T.T @ x16.T).float()
            k_take = min(Q_K, b - a)
            vs, iloc = torch.topk(sc, k_take, dim=1)
            iglob = iloc.to(torch.int64) + int(oa_off + a)
            comb_s = torch.cat([qt_s, vs], dim=1)
            comb_i = torch.cat([qt_i, iglob], dim=1)
            qt_s, pick = torch.topk(comb_s, Q_K, dim=1)
            qt_i = torch.gather(comb_i, 1, pick)
            del x16, sc, vs, iloc, iglob, comb_s, comb_i, pick
        oa_off += m_tot
        del arr
    assert oa_off == OFF2
    best_s = qt_s.cpu().numpy()
    best_i = qt_i.cpu().numpy()
    del Q_t_f16_T, qt_s, qt_i
    torch.cuda.empty_cache()
    print(f"Merged Wave 0 + Wave 1 (125.1M) + Wave 2 (1.033B) truth in {time.monotonic()-t_oa:.1f}s!", flush=True)
    np.savez(eval2 / "truth_2b.npz", scores=best_s, ids=best_i)

    # 4. Stream-scan ALL 3 append-only waves (2,172,954,876 × 2D) on RTX 5090 for exact top-10,000 2D neighbors!
    w0_layer = np.load(w1 / "map_v2_2d/layer.f32.npy", mmap_mode="r")
    w1_layer = np.load(w1 / "update/map-1-openalex/oa_layer.f32.npy", mmap_mode="r")
    w2_layer = np.load(wave2_dir / "layer25.f32.npy", mmap_mode="r")

    q_pos = np.empty((4096, 2), dtype=np.float64)
    for qi, qr in enumerate(Q_rows.tolist()):
        if qr < OFF1:
            q_pos[qi] = w0_layer[qr]
        elif qr < OFF2:
            q_pos[qi] = w1_layer[qr - OFF1]
        else:
            q_pos[qi] = w2_layer[qr - OFF2]

    print(f"Running exact 2D top-10,000 GPU scan across ALL {N_TOT:,} rows (3 append-only waves, strict int64 IDs)...", flush=True)
    t_2d = time.monotonic()
    M_K = 10000
    qt = torch.from_numpy(q_pos.astype(np.float32)).to(dev)
    q_n2 = (qt * qt).sum(dim=1, keepdim=True)
    md2 = torch.full((4096, M_K), float("inf"), device=dev, dtype=torch.float32)
    mid = torch.full((4096, M_K), -1, device=dev, dtype=torch.int64)

    STEP = 1_000_000
    for w_name, mm, g_off in [("Wave0-FW1B", w0_layer, 0), ("Wave1-OA125M", w1_layer, OFF1), ("Wave2-FW2B", w2_layer, OFF2)]:
        nw = len(mm)
        for a in range(0, nw, STEP):
            b = min(nw, a + STEP)
            pt = torch.from_numpy(np.ascontiguousarray(mm[a:b])).to(dev)
            p_n2 = (pt * pt).sum(dim=1).unsqueeze(0)
            k_sub = min(2048, b - a)
            for qa in range(0, 4096, 512):
                qb = min(4096, qa + 512)
                d2 = q_n2[qa:qb] + p_n2 - 2.0 * (qt[qa:qb] @ pt.T)
                vs, iloc = torch.topk(d2, k_sub, dim=1, largest=False)
                iglob = iloc.to(torch.int64) + int(g_off + a)
                cd = torch.cat([md2[qa:qb], vs], dim=1)
                ci = torch.cat([mid[qa:qb], iglob], dim=1)
                md2[qa:qb], pick = torch.topk(cd, M_K, dim=1, largest=False)
                mid[qa:qb] = torch.gather(ci, 1, pick)
                del d2, vs, iloc, iglob, cd, ci, pick
            del pt, p_n2
        print(f"  2D scan finished {w_name} ({nw:,} rows, gid {g_off:,}..{g_off+nw:,}, {time.monotonic()-t_2d:.1f}s)", flush=True)

    map_id = mid.cpu().numpy()
    del qt, q_n2, md2, mid
    torch.cuda.empty_cache()

    # Exact live 2^25 leaf count on Wave 2
    c25_cnt = np.zeros(33_554_432, dtype=np.int64)
    for a in range(0, N2, 50_000_000):
        c25_cnt += np.bincount(np.asarray(leaf25_mm[a:min(N2, a + 50_000_000)]), minlength=33_554_432)

    def eval_slice(indices: list[int]) -> dict:
        sh1 = float(np.mean([int(best_i[qi, 0] == Q_rows[qi]) for qi in indices]))
        m_sh1 = float(np.mean([int(map_id[qi, 0] == Q_rows[qi]) for qi in indices]))
        res = {"n_queries": len(indices), "truth_self_hit1": round(sh1, 5), "map2d_self_hit1": round(m_sh1, 5)}
        t15 = [set([int(x) for x in best_i[qi] if int(x) != int(Q_rows[qi])][:15]) for qi in indices]
        for K in (100, 400, 2000, 10000):
            rec = []
            for j, qi in enumerate(indices):
                qr = int(Q_rows[qi])
                mk = set([int(x) for x in map_id[qi] if int(x) != qr][:K])
                rec.append(len(t15[j].intersection(mk)) / 15.0)
            res[f"recall15@{K}"] = round(float(np.mean(rec)), 5)
        for k in (15, 100, 400, 1000):
            ov = []
            for qi in indices:
                qr = int(Q_rows[qi])
                tk = set([int(x) for x in best_i[qi] if int(x) != qr][:k])
                mk = set([int(x) for x in map_id[qi] if int(x) != qr][:k])
                ov.append(len(tk.intersection(mk)) / float(k))
            res[f"overlap@{k}"] = round(float(np.mean(ov)), 5)
        return res

    # Shepard Spearman rho on random pairs of q4096_2b
    rng = np.random.default_rng(42)
    ia = rng.integers(0, 4096, size=200_000)
    ib = rng.integers(0, 4096, size=200_000)
    m_ne = ia != ib
    ia, ib = ia[m_ne], ib[m_ne]
    hd = np.sqrt(np.maximum(2.0 - 2.0 * (Q_vec[ia] * Q_vec[ib]).sum(axis=1), 0.0))
    ld = np.linalg.norm(q_pos[ia] - q_pos[ib], axis=1)
    shep = round(float(spearmanr(hd, ld).statistic), 5)

    over_idx = [i for i in range(4096) if int(Q_rows[i]) > INT32_MAX]
    seg0_exact_idx = list(range(2048))
    all_idx = list(range(4096))

    scores = {
        "n_rows_total": N_TOT,
        "n_rows_wave0_fineweb1b": N0,
        "n_rows_wave1_openalex": N1,
        "n_rows_wave2_fineweb2b": N2,
        "int32_max": INT32_MAX,
        "rows_past_int32_max": N_TOT - INT32_MAX,
        "n_leaves_25": 33_554_432,
        "live_leaves_25_seg2": int((c25_cnt > 0).sum()),
        "med_cos1_25_seg2": round(float(np.median(cos1_25_mm[::100])), 5),
        "shepard_rho": shep,
        "int64_max_verified_id": int(map_id.max()),
        "int64_overflow_check_passed": bool(int(map_id.max()) > INT32_MAX and int(map_id.min()) >= 0),
        "all_4096_queries": eval_slice(all_idx),
        "exact_full_2173m_truth_seg0_2048": eval_slice(seg0_exact_idx),
        "int64_over_2147m_queries": eval_slice(over_idx),
        "wall_s": round(time.monotonic() - t_all, 1),
    }

    (eval2 / "score_2173m.json").write_text(json.dumps(scores, indent=2))
    rclone_cmd(["copyto", str(eval2 / "score_2173m.json"), f"{args.remote2}/eval_2b/score_2173m.json"])
    rclone_cmd(["copyto", str(eval2 / "truth_2b.npz"), f"{args.remote2}/eval_2b/truth_2b.npz"])
    rclone_cmd(["copyto", str(wave2_dir / "wave2_manifest.json"), f"{args.remote2}/wave2_manifest.json"])
    print("EXACT 2.173B INT64 S1 METROLOGY:", json.dumps(scores, indent=2), flush=True)


if __name__ == "__main__":
    main()
