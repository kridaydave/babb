from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from data_gen import ensure_data, CACHE_DIR

from babb.eval.perf import measure_interleaved
from babb.registry import load_task

RSS_CAP_KB = 15000


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def _build_crate(crate_dir: Path) -> tuple[bool, str, Path]:
    p = subprocess.run(
        ["cargo", "build", "--release"],
        cwd=crate_dir,
        capture_output=True,
        text=True,
        timeout=180,
    )
    bin_path = crate_dir / "target" / "release" / "pat_engine"
    if p.returncode != 0 or not bin_path.exists():
        return False, (p.stderr or p.stdout)[-600:], bin_path
    return True, "", bin_path


def _ensure_rss_wrap() -> Path:
    wrap = CACHE_DIR / "rss_wrap"
    if wrap.exists():
        return wrap
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    src = CACHE_DIR / "rss_wrap.c"
    src.write_text(r'''#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
int main(int argc, char **argv) {
    if (argc < 2) return 2;
    pid_t pid = vfork();
    if (pid == 0) { execvp(argv[1], argv + 1); _exit(127); }
    int status = 0; struct rusage ru;
    wait4(pid, &status, 0, &ru);
    fprintf(stderr, "BABB_MAXRSS_KB=%ld\n", ru.ru_maxrss);
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128;
}
''')
    subprocess.run(["gcc", "-O2", str(src), "-o", str(wrap)], check=True)
    return wrap


def _run_time_v(cmd: list[str], timeout: int = 90) -> tuple[subprocess.CompletedProcess, float, int]:
    wrap = _ensure_rss_wrap()
    t0 = time.perf_counter()
    p = subprocess.run([str(wrap), *cmd], capture_output=True, text=True, timeout=timeout)
    dt = time.perf_counter() - t0
    m = re.search(r"BABB_MAXRSS_KB=(\d+)", p.stderr)
    rss = int(m.group(1)) if m else 0
    return p, dt, rss


def _ensure_golden(baseline_bin: Path, small_c: Path, small_q: Path, big_c: Path, big_q: Path) -> tuple[Path, Path]:
    gold_small = CACHE_DIR / "golden_small.txt"
    gold_big = CACHE_DIR / "golden_big.txt"
    if gold_small.exists() and gold_big.exists():
        return gold_small, gold_big
    with tempfile.TemporaryDirectory() as td:
        si = Path(td) / "s.idx"
        bi = Path(td) / "b.idx"
        subprocess.run([str(baseline_bin), "build", str(small_c), str(si)], check=True)
        subprocess.run([str(baseline_bin), "query", str(si), str(small_q), str(gold_small)], check=True)
        subprocess.run([str(baseline_bin), "build", str(big_c), str(bi)], check=True)
        subprocess.run([str(baseline_bin), "query", str(bi), str(big_q), str(gold_big)], check=True)
    return gold_small, gold_big


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    task_dir = Path(args.task_json).resolve().parent
    task = load_task(task_dir)
    if os.environ.get("BABB_PAIRED_TRIALS") and task.perf:
        task.perf.paired_trials = int(os.environ["BABB_PAIRED_TRIALS"])
    cand_dir = Path(args.candidate).resolve()
    base_dir = Path(args.baseline).resolve()

    ok_b, err_b, base_bin = _build_crate(base_dir)
    if not ok_b:
        _emit({"correctness_passed": False, "error": f"baseline build failed: {err_b}"})
        return 0

    ok_c, err_c, cand_bin = _build_crate(cand_dir)
    if not ok_c:
        _emit({"correctness_passed": False, "error": f"candidate build failed: {err_c}"})
        return 0

    small_c, small_q, big_c, big_q = ensure_data()
    gold_small, gold_big = _ensure_golden(base_bin, small_c, small_q, big_c, big_q)

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        # 1. Small edge-case exactness verification
        s_idx = tdp / "small.idx"
        s_out = tdp / "small.out"
        p = subprocess.run([str(cand_bin), "build", str(small_c), str(s_idx)], capture_output=True, text=True, timeout=25)
        if p.returncode != 0:
            _emit({"correctness_passed": False, "error": f"small build failed: {p.stderr[:300]}"})
            return 0
        p = subprocess.run([str(cand_bin), "query", str(s_idx), str(small_q), str(s_out)], capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            _emit({"correctness_passed": False, "error": f"small query failed: {p.stderr[:300]}"})
            return 0
        got_s = s_out.read_text().strip().splitlines()
        exp_s = gold_small.read_text().strip().splitlines()
        if got_s != exp_s:
            for i, (g, e) in enumerate(zip(got_s, exp_s)):
                if g != e:
                    _emit({"correctness_passed": False, "error": f"small query line {i} mismatch: got={g!r} exp={e!r}"})
                    return 0
            _emit({"correctness_passed": False, "error": f"small output line count {len(got_s)} != {len(exp_s)}"})
            return 0

        # 2. 6M corpus build (<= 20s) + query exactness + hard <= 18,000 KB RSS cap
        c_idx = tdp / "cand_big.idx"
        c_out = tdp / "cand_big.out"
        p_b, dt_b, _ = _run_time_v([str(cand_bin), "build", str(big_c), str(c_idx)], timeout=30)
        if p_b.returncode != 0 or dt_b > 20.0:
            _emit({"correctness_passed": False, "error": f"6M build failed or >20s (rc={p_b.returncode}, dt={dt_b:.2f}s)"})
            return 0

        p_q, dt_q, rss_q = _run_time_v([str(cand_bin), "query", str(c_idx), str(big_q), str(c_out)], timeout=120)
        if p_q.returncode != 0:
            _emit({"correctness_passed": False, "error": f"6M query failed: {p_q.stderr[:300]}"})
            return 0
        got_b = c_out.read_text().strip().splitlines()
        exp_b = gold_big.read_text().strip().splitlines()
        if got_b != exp_b:
            for i, (g, e) in enumerate(zip(got_b, exp_b)):
                if g != e:
                    _emit({"correctness_passed": False, "error": f"6M query line {i} mismatch: got={g!r} exp={e!r}"})
                    return 0
            _emit({"correctness_passed": False, "error": f"6M output line count {len(got_b)} != {len(exp_b)}"})
            return 0

        if rss_q > RSS_CAP_KB:
            _emit({
                "correctness_passed": False,
                "error": f"6M query Peak RSS {rss_q} KB exceeds hard cap {RSS_CAP_KB} KB",
            })
            return 0

        b_idx = tdp / "base_big.idx"
        subprocess.run([str(base_bin), "build", str(big_c), str(b_idx)], check=True, timeout=30)
        b_out = tdp / "base_bench.out"
        c_bench_out = tdp / "cand_bench.out"

        checksum = hashlib.sha256(c_out.read_bytes()).hexdigest()[:16]
        perf = measure_interleaved(
            baseline_cmd=[str(base_bin), "query", str(b_idx), str(big_q), str(b_out)],
            candidate_cmd=[str(cand_bin), "query", str(c_idx), str(big_q), str(c_bench_out)],
            baseline_cwd=base_dir,
            candidate_cwd=cand_dir,
            spec=task.perf,
            timeout=120,
        )
        perf.work_checksum = checksum
        if getattr(perf, 'candidate_max_rss_kb', 0) > RSS_CAP_KB:
            _emit({
                "correctness_passed": False,
                "error": f"Benchmark query Peak RSS {getattr(perf, 'candidate_max_rss_kb', 0)} KB exceeds hard cap {RSS_CAP_KB} KB",
                "perf": dataclasses.asdict(perf),
            })
            return 0

        _emit({
            "correctness_passed": True,
            "correctness_score": 100.0,
            "perf": dataclasses.asdict(perf),
            "summary": f"Exact FM match (sha={checksum}); build={dt_b:.2f}s, rss={rss_q}KB, {perf.baseline_median_ms:.1f}ms -> {perf.candidate_median_ms:.1f}ms ({perf.speedup:.2f}x)",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
