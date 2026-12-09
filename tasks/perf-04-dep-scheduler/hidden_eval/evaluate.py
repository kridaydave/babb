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


def _gen_dag(root: Path, n_nodes: int, seed: int) -> tuple[Path, Path, Path]:
    rng = random.Random(seed)
    np = root / "nodes.tsv"
    ep = root / "edges.tsv"
    cp = root / "changed.txt"
    layers = 32
    per_layer = n_nodes // layers
    with np.open("w", encoding="utf-8") as nf:
        for i in range(n_nodes):
            nf.write(f"crate_target_module_{i:05d}\t{rng.randint(10, 500)}\n")
    with ep.open("w", encoding="utf-8") as ef:
        for i in range(n_nodes):
            layer = i // per_layer
            if layer == 0:
                continue
            k = rng.randint(2, 4)
            seen = set()
            for _ in range(k):
                prev_layer = max(0, layer - rng.randint(1, min(3, layer)))
                dep = prev_layer * per_layer + rng.randrange(per_layer)
                if dep < i and dep not in seen:
                    seen.add(dep)
                    ef.write(f"crate_target_module_{i:05d}\tcrate_target_module_{dep:05d}\n")
    with cp.open("w", encoding="utf-8") as cf:
        for i in rng.sample(range(per_layer * 2), 6):
            cf.write(f"crate_target_module_{i:05d}\n")
    return np, ep, cp


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    base = Path(args.baseline)
    cand = Path(args.candidate)
    task = load_task(Path(args.task_json).parent)
    assert task.perf is not None
    if os.environ.get("BABB_PAIRED_TRIALS"):
        task.perf.paired_trials = int(os.environ["BABB_PAIRED_TRIALS"])

    for label, d in (("baseline", base), ("candidate", cand)):
        res = subprocess.run(["cargo", "build", "--release"], cwd=str(d), capture_output=True, text=True)
        if res.returncode != 0:
            _emit({"correctness_passed": False, "error": f"{label} build failed: {res.stderr[-1000:]}"})
            return 0

    t_res = subprocess.run(["cargo", "test", "--release"], cwd=str(cand), capture_output=True, text=True)
    if t_res.returncode != 0:
        _emit({"correctness_passed": False, "error": f"cargo test failed: {t_res.stderr[-800:]}"})
        return 0

    b_bin = base / "target" / "release" / "dep_planner"
    c_bin = cand / "target" / "release" / "dep_planner"

    with tempfile.TemporaryDirectory(prefix="babb_dag_") as td:
        tdir = Path(td)
        np, ep, cp = _gen_dag(tdir, n_nodes=2560, seed=777)
        bo = subprocess.run([str(b_bin), str(np), str(ep), str(cp)], capture_output=True, text=True, check=True).stdout
        co = subprocess.run([str(c_bin), str(np), str(ep), str(cp)], capture_output=True, text=True, check=True).stdout
        if bo != co:
            _emit({"correctness_passed": False, "error": f"Output mismatch!\nBASE:\n{bo}\nCAND:\n{co}"})
            return 0
        checksum = hashlib.sha256(co.encode("utf-8")).hexdigest()[:16]

        perf = measure_interleaved(
            [str(b_bin), str(np), str(ep), str(cp)],
            [str(c_bin), str(np), str(ep), str(cp)],
            base,
            cand,
            task.perf,
            timeout=90,
        )
        perf.work_checksum = checksum
        _emit({
            "correctness_passed": True,
            "correctness_score": 100.0,
            "perf": dataclasses.asdict(perf),
            "summary": (
                f"Exact match (sha={checksum}); wall {perf.baseline_median_ms:.1f}ms -> {perf.candidate_median_ms:.1f}ms "
                f"({perf.speedup:.2f}x), RSS {perf.baseline_rss_kb}KB -> {perf.candidate_rss_kb}KB ({perf.rss_ratio:.2f}x)"
            ),
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
