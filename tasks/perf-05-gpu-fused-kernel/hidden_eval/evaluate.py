from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from babb.eval.gpu import run_colab_gpu_script
from babb.registry import load_task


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
    gpu_backend = os.environ.get("BABB_GPU_BACKEND", "cpu-check")

    v_res = subprocess.run([sys.executable, "verify.py"], cwd=str(cand), capture_output=True, text=True, timeout=60)
    if v_res.returncode != 0:
        _emit({"correctness_passed": False, "error": f"CPU verify.py failed: {v_res.stderr or v_res.stdout}"})
        return 0

    s_res = subprocess.run([sys.executable, "-m", "py_compile", "kernel.py", "ops.py"], cwd=str(cand), capture_output=True, text=True)
    if s_res.returncode != 0:
        _emit({"correctness_passed": False, "error": f"Syntax error: {s_res.stderr}"})
        return 0

    if gpu_backend == "cpu-check":
        _emit({
            "correctness_passed": True,
            "correctness_score": 100.0,
            "skipped": True,
            "skip_reason": "no_gpu",
            "summary": "CPU numerical check passed; GPU kernel timing skipped (run with --gpu-backend colab or local).",
        })
        return 0

    gpu_runner = Path(__file__).resolve().parent / "gpu_bench_runner.py"
    if gpu_backend == "local":
        with tempfile.TemporaryDirectory(prefix="babb_gpu_local_") as td:
            root = Path(td)
            shutil.copytree(base, root / "baseline")
            shutil.copytree(cand, root / "candidate")
            proc = subprocess.run([sys.executable, str(gpu_runner), str(root)], capture_output=True, text=True, timeout=240)
            stdout = proc.stdout or ""
            if "BABB_JSON_START" not in stdout:
                _emit({"correctness_passed": False, "error": f"Local GPU run failed: {proc.stderr[-1000:]}"})
                return 0
            data = json.loads(stdout.split("BABB_JSON_START", 1)[1].split("BABB_JSON_END", 1)[0].strip())
            if not data.get("correctness_passed"):
                _emit({"correctness_passed": False, "error": data.get("error", "GPU check failed")})
                return 0
            data["gpu_backend_used"] = f"local:{data.pop('gpu_name', 'cuda')}"
            data.pop("correctness_passed", None)
            _emit({"correctness_passed": True, "correctness_score": 100.0, "perf": data})
            return 0

    if gpu_backend == "colab":
        bundle: dict[str, Path] = {}
        for side, d in (("baseline", base), ("candidate", cand)):
            for fname in ("kernel.py", "ops.py"):
                p = d / fname
                if p.exists():
                    bundle[f"{side}/{fname}"] = p
        gpu_type = task.perf.colab_gpu if task.perf else "T4"
        try:
            data = run_colab_gpu_script(gpu_runner, bundle, gpu_type=gpu_type, timeout=300)
        except Exception as exc:
            _emit({"correctness_passed": False, "error": f"Colab CLI GPU execution failed: {exc}"})
            return 0
        if not data.get("correctness_passed"):
            _emit({"correctness_passed": False, "error": data.get("error", "Colab GPU check failed")})
            return 0
        data.pop("correctness_passed", None)
        data.pop("gpu_name", None)
        _emit({"correctness_passed": True, "correctness_score": 100.0, "perf": data})
        return 0

    _emit({"correctness_passed": False, "error": f"Unknown gpu_backend: {gpu_backend}"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
