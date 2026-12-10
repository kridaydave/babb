from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import random
import subprocess
import tempfile
from pathlib import Path

from babb.eval.perf import measure_interleaved
from babb.registry import load_task


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def _gen_edge_case(root: Path) -> tuple[Path, Path]:
    # Tradeoff diamond + cycles + zero-toll edges + parallel edges + TOGGLE + UPD!
    edges = [
        (0, 1, 2, 10, 0),   # fast expensive
        (1, 3, 2, 10, 0),
        (0, 2, 6, 3, 0),    # medium
        (2, 3, 6, 3, 0),
        (0, 2, 15, 0, 0),   # slow free parallel edge!
        (2, 3, 15, 0, 0),
        (1, 2, 1, 1, 0),    # cross edge: 0->1->2->3 time=2+1+6=9, toll=10+1+3=14!
        (2, 1, 1, 0, 0),    # cycle edge!
        (0, 3, 1, 5, 2),    # tagged shortcut
    ]
    g = root / "edge_g.txt"
    lines = [f"5 {len(edges)}"] + [f"{u} {v} {tw} {cw} {tg}" for u, v, tw, cw, tg in edges]
    g.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ops = root / "edge_o.txt"
    ops.write_text(
        "RCSP 0 3 25 2\n"
        "RCSP 0 3 15 2\n"
        "RCSP 0 3 10 2\n"
        "RCSP 0 3 0 2\n"
        "RCSP 0 3 5 0\n"
        "RCSP 0 4 100 0\n"
        "RCSP 2 2 0 65535\n"
        "TOGGLE 8 0\n"
        "RCSP 0 3 5 0\n"
        "UPD 2 1 1\n"
        "RCSP 0 3 4 2\n"
        "TOGGLE 4 0\n"
        "RCSP 0 3 0 2\n",
        encoding="utf-8",
    )
    return g, ops


def _gen_scale(root: Path, seed: int = 2026) -> tuple[Path, Path]:
    rng = random.Random(seed)
    # 60x60 directed grid + highway shortcuts (high toll, low time) + cheap local edges (low toll, high time)
    # Creates classic massive Pareto-label blowup for naive forward label-setting Dijkstra, while reverse dual-metric A* cuts search space by 20-40x!
    W = 45
    H = 45
    n = W * H
    edges = []
    for r in range(H):
        for c in range(W):
            u = r * W + c
            for dr, dc in ((0, 1), (1, 0), (0, -1), (-1, 0)):
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W:
                    v = nr * W + nc
                    # Cheap slow local road
                    edges.append((u, v, rng.randint(25, 45), rng.randint(1, 5), rng.choice([0, 0, 0, 1])))
                    # Fast expensive express parallel edge on 40% of grid links!
                    if rng.random() < 0.45:
                        edges.append((u, v, rng.randint(4, 12), rng.randint(15, 35), rng.choice([0, 0, 2])))
            # Occasional long highway jump
            if r + 5 < H and c + 5 < W and (r + c) % 4 == 0:
                v = (r + 5) * W + (c + 5)
                edges.append((u, v, rng.randint(25, 50), rng.randint(80, 160), rng.choice([0, 4])))

    g = root / "scale_g.txt"
    with g.open("w", encoding="utf-8") as f:
        f.write(f"{n} {len(edges)}\n")
        for u, v, tw, cw, tg in edges:
            f.write(f"{u} {v} {tw} {cw} {tg}\n")

    ops = root / "scale_o.txt"
    masks = [0, 0, 1, 2, 4]
    with ops.open("w", encoding="utf-8") as f:
        for i in range(45):
            if i % 15 == 5:
                f.write(f"UPD {rng.randrange(len(edges))} {rng.randint(5, 50)} {rng.randint(0, 40)}\n")
            elif i % 15 == 10:
                f.write(f"TOGGLE {rng.randrange(len(edges))} {rng.choice([0, 1])}\n")
            else:
                # Long diagonal queries across the grid with tight-to-medium toll budgets (forces deep Pareto tradeoffs!)
                s = rng.randrange(0, 15) * W + rng.randrange(0, 15)
                t = rng.randrange(H - 15, H) * W + rng.randrange(W - 15, W)
                budget = rng.randint(240, 620)
                f.write(f"RCSP {s} {t} {budget} {masks[rng.randrange(len(masks))]}\n")
    return g, ops


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    base = Path(args.baseline).resolve()
    cand = Path(args.candidate).resolve()
    task = load_task(Path(args.task_json).parent)
    assert task.perf is not None
    if os.environ.get("BABB_PAIRED_TRIALS"):
        task.perf.paired_trials = int(os.environ["BABB_PAIRED_TRIALS"])

    for label, d in (("baseline", base), ("candidate", cand)):
        subprocess.run(["make", "clean"], cwd=str(d), capture_output=True)
        res = subprocess.run(["make"], cwd=str(d), capture_output=True, text=True)
        if res.returncode != 0:
            _emit({"correctness_passed": False, "error": f"{label} build failed: {res.stderr[-1000:]}"})
            return 0

    b_bin = base / "router"
    c_bin = cand / "router"

    with tempfile.TemporaryDirectory(prefix="babb_hp02_") as td:
        tdir = Path(td)
        eg, eo = _gen_edge_case(tdir)
        bo_e = subprocess.run([str(b_bin), str(eg), str(eo)], capture_output=True, text=True, check=True).stdout
        co_e = subprocess.run([str(c_bin), str(eg), str(eo)], capture_output=True, text=True, check=True).stdout
        if bo_e != co_e:
            _emit({"correctness_passed": False, "error": f"Edge case mismatch:\nBASE:\n{bo_e}\nCAND:\n{co_e}"})
            return 0

        sg, so = _gen_scale(tdir)
        bo_s = subprocess.run([str(b_bin), str(sg), str(so)], capture_output=True, text=True, check=True).stdout
        co_s = subprocess.run([str(c_bin), str(sg), str(so)], capture_output=True, text=True, check=True).stdout
        if bo_s != co_s:
            bl, cl = bo_s.splitlines(), co_s.splitlines()
            diff_msg = f"len {len(bl)} vs {len(cl)}"
            for idx, (a, b) in enumerate(zip(bl, cl)):
                if a != b:
                    diff_msg = f"line {idx}: expected {a}, got {b}"
                    break
            _emit({"correctness_passed": False, "error": f"Scale mismatch ({diff_msg})"})
            return 0

        checksum = hashlib.sha256(co_s.encode("utf-8")).hexdigest()[:16]
        perf = measure_interleaved(
            baseline_cmd=[str(b_bin), str(sg), str(so)],
            candidate_cmd=[str(c_bin), str(sg), str(so)],
            baseline_cwd=base,
            candidate_cwd=cand,
            spec=task.perf,
            timeout=60,
        )
        perf.work_checksum = checksum
        _emit({
            "correctness_passed": True,
            "correctness_score": 100.0,
            "perf": dataclasses.asdict(perf),
            "summary": f"Exact RCSP match (sha={checksum}); {perf.baseline_median_ms:.1f}ms -> {perf.candidate_median_ms:.1f}ms ({perf.speedup:.2f}x)",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
