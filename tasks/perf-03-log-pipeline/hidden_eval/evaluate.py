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


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def _gen_log(path: Path, n_lines: int, seed: int) -> None:
    rng = random.Random(seed)
    services = [f"svc-{i:02d}.prod" for i in range(24)]
    statuses = [200, 200, 200, 201, 204, 400, 404, 429, 500, 502, 503]
    msgs = ["ok", "cache hit", "upstream timeout", "retry succeeded", ""]
    with path.open("w", encoding="utf-8") as f:
        for i in range(n_lines):
            if i % 37 == 0:
                f.write(f"ts=BAD svc=auth status=200 lat_us=10\n")
                continue
            if i % 53 == 0:
                f.write(f'ts=1700000050 svc=bad status=99 lat_us=10 msg="bad status digits"\n')
                continue
            ts = 1700000000 + rng.randint(0, 2000)
            svc = services[rng.randrange(len(services))]
            st = statuses[rng.randrange(len(statuses))]
            lat = rng.randint(50, 95000)
            if i % 4 == 0:
                f.write(f"ts={ts} svc={svc} status={st} lat_us={lat}\n")
            else:
                msg = msgs[rng.randrange(len(msgs))]
                f.write(f'ts={ts} svc={svc} status={st} lat_us={lat} msg="{msg}"\n')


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
        res = subprocess.run(["make", "clean", "all"], cwd=str(d), capture_output=True, text=True)
        if res.returncode != 0:
            _emit({"correctness_passed": False, "error": f"{label} build failed: {res.stderr[-1000:]}"})
            return 0

    t_res = subprocess.run(["make", "test"], cwd=str(cand), capture_output=True, text=True)
    if t_res.returncode != 0:
        _emit({"correctness_passed": False, "error": f"make test failed: {t_res.stdout} {t_res.stderr}"})
        return 0

    b_bin = base / "logagg"
    c_bin = cand / "logagg"

    with tempfile.TemporaryDirectory(prefix="babb_log_") as td:
        tdir = Path(td)
        big = tdir / "scale.log"
        # 180k lines (~12 MB) -> baseline std::regex takes ~1.2-2.0s, zero-copy ~15-25ms!
        _gen_log(big, n_lines=180000, seed=9001)
        bo = subprocess.run([str(b_bin), str(big), "1700000200", "1700001800"], capture_output=True, text=True, check=True).stdout
        co = subprocess.run([str(c_bin), str(big), "1700000200", "1700001800"], capture_output=True, text=True, check=True).stdout
        if bo != co:
            _emit({"correctness_passed": False, "error": f"Output mismatch on hidden scale log!\nBASE:\n{bo[:500]}\nCAND:\n{co[:500]}"})
            return 0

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
            [sys.executable, str(wrapper), str(b_bin), str(big), "1700000200", "1700001800"],
            [sys.executable, str(wrapper), str(c_bin), str(big), "1700000200", "1700001800"],
            base,
            cand,
            task.perf,
            timeout=90,
        )
        _emit({
            "correctness_passed": True,
            "correctness_score": 100.0,
            "perf": dataclasses.asdict(perf),
            "summary": f"Exact match; {perf.baseline_median_ms:.1f}ms -> {perf.candidate_median_ms:.1f}ms ({perf.speedup:.2f}x)",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
