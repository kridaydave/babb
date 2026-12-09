from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from babb.eval.perf import measure_interleaved
from babb.registry import load_task


def _gen_dataset(root: Path, n_cust: int, n_orders: int, seed: int) -> tuple[Path, Path]:
    rng = random.Random(seed)
    regions = ["us-east", "us-west", "eu-west", "eu-central", "ap-south", "ap-northeast"]
    tiers = ["free", "starter", "pro", "enterprise"]
    statuses = ["completed", "settled", "pending", "cancelled", "refunded"]
    c_path = root / f"customers_{seed}.csv"
    o_path = root / f"orders_{seed}.csv"
    with c_path.open("w", encoding="utf-8") as cf:
        cf.write("customer_id,name,region,tier,active\n")
        for i in range(n_cust):
            reg = regions[rng.randrange(len(regions))]
            tier = tiers[rng.randrange(len(tiers))]
            active = "true" if rng.random() < 0.78 else "false"
            name = f'"Corp, {i}"' if i % 11 == 0 else f"Cust{i}"
            cf.write(f"cust_{i:06d},{name},{reg},{tier},{active}\n")
    with o_path.open("w", encoding="utf-8") as of:
        of.write("order_id,customer_id,status,amount_cents,note\n")
        for i in range(n_orders):
            cid = f"cust_{rng.randrange(n_cust + 200):06d}"
            st = statuses[rng.randrange(len(statuses))]
            amt = rng.randint(100, 250000)
            note = f'"note, ""{i}"""' if i % 17 == 0 else "std"
            of.write(f"ord_{i:07d},{cid},{st},{amt},{note}\n")
    return c_path, o_path


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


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

    # Build both release binaries.
    for label, d in (("baseline", base), ("candidate", cand)):
        res = subprocess.run(["cargo", "build", "--release"], cwd=str(d), capture_output=True, text=True)
        if res.returncode != 0:
            _emit({"correctness_passed": False, "error": f"{label} build failed: {res.stderr[-1000:]}"})
            return 0

    b_bin = base / "target" / "release" / "query_engine"
    c_bin = cand / "target" / "release" / "query_engine"

    # Run candidate unit tests first.
    t_res = subprocess.run(["cargo", "test", "--release"], cwd=str(cand), capture_output=True, text=True)
    if t_res.returncode != 0:
        _emit({"correctness_passed": False, "error": f"cargo test failed: {t_res.stdout[-800:]} {t_res.stderr[-800:]}"})
        return 0

    with tempfile.TemporaryDirectory(prefix="babb_qeng_") as td:
        tdir = Path(td)
        # Edge-case correctness dataset: quotes, ties, duplicate customer_ids, empty filter result.
        ec = tdir / "edge_c.csv"
        eo = tdir / "edge_o.csv"
        ec.write_text(
            'customer_id,name,region,tier,active\n'
            'c1,"A,B",z-reg,pro,true\n'
            'c1,"Dup",a-reg,free,false\n'
            'c2,"Quote ""X""",a-reg,pro,true\n'
            'c3,Plain,a-reg,enterprise,true\n',
            encoding="utf-8",
        )
        eo.write_text(
            'order_id,customer_id,status,amount_cents,note\n'
            'o1,c1,completed,5000,"has,comma"\n'
            'o2,c2,settled,5000,"q ""1"""\n'
            'o3,c3,completed,5000,tie\n'
            'o4,c1,refunded,99999,no\n',
            encoding="utf-8",
        )
        for min_amt in ("1000", "999999"):
            bo = subprocess.run([str(b_bin), str(ec), str(eo), min_amt], capture_output=True, text=True, check=True).stdout
            co = subprocess.run([str(c_bin), str(ec), str(eo), min_amt], capture_output=True, text=True, check=True).stdout
            if bo != co:
                _emit({"correctness_passed": False, "error": f"Edge-case mismatch for min={min_amt}:\nBASE:\n{bo}\nCAND:\n{co}"})
                return 0

        # Scale dataset: 3,500 customers x 60,000 orders -> baseline nested-loop takes ~1.5-3s, hash join ~25ms.
        c_big, o_big = _gen_dataset(tdir, n_cust=3500, n_orders=60000, seed=4242)
        bo_big = subprocess.run([str(b_bin), str(c_big), str(o_big), "25000"], capture_output=True, text=True, check=True).stdout
        co_big = subprocess.run([str(c_bin), str(c_big), str(o_big), "25000"], capture_output=True, text=True, check=True).stdout
        if bo_big != co_big:
            _emit({"correctness_passed": False, "error": "Scale workload output mismatch vs baseline!"})
            return 0
        checksum = hashlib.sha256(co_big.encode("utf-8")).hexdigest()[:16]

        # Interleaved A/B timing via tiny wrapper that emits checksum to verify work happened.
        wrapper = tdir / "run_one.py"
        wrapper.write_text(
            "import hashlib, json, subprocess, sys, time\n"
            "t0 = time.perf_counter_ns()\n"
            "out = subprocess.check_output(sys.argv[1:])\n"
            "ms = (time.perf_counter_ns() - t0) / 1e6\n"
            "h = hashlib.sha256(out).hexdigest()[:16]\n"
            "print('BABB_JSON_START')\n"
            "print(json.dumps({'metric_ms': ms, 'checksum': h}))\n"
            "print('BABB_JSON_END')\n",
            encoding="utf-8",
        )
        perf = measure_interleaved(
            [sys.executable, str(wrapper), str(b_bin), str(c_big), str(o_big), "25000"],
            [sys.executable, str(wrapper), str(c_bin), str(c_big), str(o_big), "25000"],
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
            "summary": f"Exact match (sha={checksum}); {perf.baseline_median_ms:.1f}ms -> {perf.candidate_median_ms:.1f}ms ({perf.speedup:.2f}x)",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
