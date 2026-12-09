from __future__ import annotations

import json
import math
import os
import platform
import statistics
import subprocess
import time
from pathlib import Path
from typing import Any

from babb.schema import PerfMeasurement, PerfSpec


def _run_with_rusage(
    cmd: list[str], cwd: Path, timeout: int, env: dict[str, str] | None = None
) -> tuple[int, str, str, float, int]:
    """Run a command and return (rc, stdout, stderr, wall_ms, peak_rss_kb)."""
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    start_ns = time.perf_counter_ns()
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=run_env,
    )
    try:
        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []
        # Read pipes while waiting via wait4 on POSIX for accurate per-child maxrss.
        out, err = proc.communicate(timeout=timeout)
        elapsed_ms = (time.perf_counter_ns() - start_ns) / 1_000_000.0
        # Fallback if wait4 already reaped by communicate; capture peak rss via /usr/bin/time if needed.
        return proc.returncode, out, err, elapsed_ms, 0
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise


def run_timed_command(
    cmd: list[str], cwd: Path, timeout: int, env: dict[str, str] | None = None
) -> tuple[int, str, str, float, int]:
    """Run cmd and collect exact child wall_ms and peak RSS in KiB using os.wait4."""
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    # Write stdout/stderr to temporary files so we can use os.wait4 directly without pipe deadlock.
    import tempfile

    with tempfile.TemporaryFile(mode="w+b") as out_f, tempfile.TemporaryFile(mode="w+b") as err_f:
        start_ns = time.perf_counter_ns()
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdout=out_f,
            stderr=err_f,
            env=run_env,
        )
        deadline = time.monotonic() + timeout
        rusage = None
        rc = -1
        while True:
            pid, status, ru = os.wait4(proc.pid, os.WNOHANG)
            if pid != 0:
                rusage = ru
                if os.WIFEXITED(status):
                    rc = os.WEXITSTATUS(status)
                elif os.WIFSIGNALED(status):
                    rc = -os.WTERMSIG(status)
                break
            if time.monotonic() > deadline:
                proc.kill()
                os.wait4(proc.pid, 0)
                raise subprocess.TimeoutExpired(cmd, timeout)
            time.sleep(0.005)
        elapsed_ms = (time.perf_counter_ns() - start_ns) / 1_000_000.0
        out_f.seek(0)
        err_f.seek(0)
        stdout = out_f.read().decode("utf-8", errors="replace")
        stderr = err_f.read().decode("utf-8", errors="replace")
        rss_kb = 0
        if rusage is not None:
            # Linux reports ru_maxrss in KiB; macOS reports bytes.
            rss_kb = int(rusage.ru_maxrss // 1024) if platform.system() == "Darwin" else int(rusage.ru_maxrss)
        return rc, stdout, stderr, elapsed_ms, rss_kb


def _extract_json_payload(stdout: str) -> dict[str, Any]:
    start_marker = "BABB_JSON_START"
    end_marker = "BABB_JSON_END"
    if start_marker in stdout and end_marker in stdout:
        body = stdout.split(start_marker, 1)[1].split(end_marker, 1)[0].strip()
        return json.loads(body)
    for line in reversed(stdout.strip().splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return {}


def _cv(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = statistics.mean(values)
    if mean <= 0:
        return 0.0
    return statistics.stdev(values) / mean


def measure_interleaved(
    baseline_cmd: list[str],
    candidate_cmd: list[str],
    baseline_cwd: Path,
    candidate_cwd: Path,
    spec: PerfSpec,
    timeout: int = 120,
    env: dict[str, str] | None = None,
) -> PerfMeasurement:
    """Interleaved A/B timing (B, C, B, C, ...) with warmup, checksum check, and RSS capture."""
    # Warmup both sides equally.
    for _ in range(spec.warmup_runs):
        rc_b, out_b, err_b, _, _ = run_timed_command(baseline_cmd, baseline_cwd, timeout, env)
        if rc_b != 0:
            raise RuntimeError(f"Baseline warmup failed (rc={rc_b}): {err_b or out_b}")
        rc_c, out_c, err_c, _, _ = run_timed_command(candidate_cmd, candidate_cwd, timeout, env)
        if rc_c != 0:
            raise RuntimeError(f"Candidate warmup failed (rc={rc_c}): {err_c or out_c}")

    base_ms: list[float] = []
    cand_ms: list[float] = []
    base_rss: list[int] = []
    cand_rss: list[int] = []
    base_checksum = ""
    cand_checksum = ""
    extra: dict[str, Any] = {}

    for trial in range(spec.paired_trials):
        # Alternate starting order on odd/even trials to cancel systematic drift.
        order = ("baseline", "candidate") if trial % 2 == 0 else ("candidate", "baseline")
        for side in order:
            cmd = baseline_cmd if side == "baseline" else candidate_cmd
            cwd = baseline_cwd if side == "baseline" else candidate_cwd
            rc, out, err, wall_ms, rss_kb = run_timed_command(cmd, cwd, timeout, env)
            if rc != 0:
                raise RuntimeError(f"{side} trial {trial} failed (rc={rc}): {err or out}")
            payload = _extract_json_payload(out)
            metric_ms = float(payload.get("metric_ms", wall_ms))
            reported_rss = int(payload.get("peak_rss_kb", rss_kb))
            checksum = str(payload.get("checksum", ""))
            if side == "baseline":
                base_ms.append(metric_ms)
                base_rss.append(reported_rss)
                if checksum:
                    base_checksum = checksum
                if "extra" in payload:
                    extra["baseline"] = payload["extra"]
            else:
                cand_ms.append(metric_ms)
                cand_rss.append(reported_rss)
                if checksum:
                    cand_checksum = checksum
                if "extra" in payload:
                    extra["candidate"] = payload["extra"]

    if base_checksum and cand_checksum and base_checksum != cand_checksum:
        raise RuntimeError(
            f"Work checksum mismatch! baseline={base_checksum} candidate={cand_checksum}"
        )

    b_med = statistics.median(base_ms)
    c_med = statistics.median(cand_ms)
    b_cv = _cv(base_ms)
    c_cv = _cv(cand_ms)
    speedup = (b_med / c_med) if c_med > 0 else 0.0

    b_rss_med = int(statistics.median(base_rss)) if base_rss else 0
    c_rss_med = int(statistics.median(cand_rss)) if cand_rss else 0
    rss_ratio = (b_rss_med / c_rss_med) if (b_rss_med > 0 and c_rss_med > 0) else 1.0

    if spec.primary_metric == "joint_time_rss" and spec.rss_weight > 0:
        w = max(0.0, min(0.8, spec.rss_weight))
        effective_speedup = (max(speedup, 1e-6) ** (1.0 - w)) * (max(rss_ratio, 1e-6) ** w)
    else:
        effective_speedup = speedup

    noisy = (b_cv > spec.max_cv_warn) or (c_cv > spec.max_cv_warn)

    return PerfMeasurement(
        baseline_median_ms=round(b_med, 3),
        candidate_median_ms=round(c_med, 3),
        baseline_range_ms=[round(min(base_ms), 3), round(max(base_ms), 3)],
        candidate_range_ms=[round(min(cand_ms), 3), round(max(cand_ms), 3)],
        baseline_cv=round(b_cv, 4),
        candidate_cv=round(c_cv, 4),
        speedup=round(speedup, 3),
        baseline_rss_kb=b_rss_med,
        candidate_rss_kb=c_rss_med,
        rss_ratio=round(rss_ratio, 3),
        effective_speedup=round(effective_speedup, 3),
        paired_trials=spec.paired_trials,
        noisy=noisy,
        work_checksum=cand_checksum or base_checksum,
        raw_baseline_ms=[round(x, 3) for x in base_ms],
        raw_candidate_ms=[round(x, 3) for x in cand_ms],
        extra=extra,
    )
