from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from babb.eval.gpu import resolve_gpu_backend
from babb.eval.hygiene import check_hygiene
from babb.eval.scoring import compute_perf_score
from babb.registry import materialize_workspace
from babb.schema import (
    AgentTrace,
    GpuBackend,
    HygieneReport,
    PerfMeasurement,
    TaskResult,
    TaskSpec,
)


def evaluate_candidate(
    task: TaskSpec,
    candidate_dir: Path,
    gpu_backend: GpuBackend = "auto",
    agent_trace: AgentTrace | None = None,
    paired_trials_override: int | None = None,
) -> TaskResult:
    """Evaluate a candidate workspace directory against the task's hidden_eval/evaluate.py."""
    eval_script = task.hidden_eval_dir / "evaluate.py"
    if not eval_script.exists():
        raise FileNotFoundError(f"Missing hidden evaluator: {eval_script}")

    with tempfile.TemporaryDirectory(prefix=f"babb_base_{task.id}_") as base_tmp:
        baseline_dir = Path(base_tmp) / "baseline"
        materialize_workspace(task, baseline_dir)

        hygiene = check_hygiene(baseline_dir, candidate_dir, task.hygiene_rules)

        env = os.environ.copy()
        env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent.parent) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        env["BABB_GPU_BACKEND"] = resolve_gpu_backend(gpu_backend)
        if paired_trials_override is not None:
            env["BABB_PAIRED_TRIALS"] = str(paired_trials_override)

        cmd = [
            sys.executable,
            str(eval_script),
            "--baseline",
            str(baseline_dir),
            "--candidate",
            str(candidate_dir),
            "--task-json",
            str(task.task_dir / "task.json"),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=max(task.timeout_seconds, 180),
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            return TaskResult(
                task_id=task.id,
                title=task.title,
                track=task.track,
                axis=task.axis,
                language=task.language,
                weight=task.weight,
                correctness_passed=False,
                correctness_score=0.0,
                perf_score=0.0 if task.perf else None,
                hygiene=hygiene,
                final_score=0.0,
                agent=agent_trace,
                error=f"Evaluator timed out after {exc.timeout}s",
            )

        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        payload: dict[str, Any] = {}
        if "BABB_EVAL_START" in stdout and "BABB_EVAL_END" in stdout:
            raw = stdout.split("BABB_EVAL_START", 1)[1].split("BABB_EVAL_END", 1)[0].strip()
            payload = json.loads(raw)
        elif proc.returncode != 0:
            return TaskResult(
                task_id=task.id,
                title=task.title,
                track=task.track,
                axis=task.axis,
                language=task.language,
                weight=task.weight,
                correctness_passed=False,
                correctness_score=0.0,
                perf_score=0.0 if task.perf else None,
                hygiene=hygiene,
                final_score=0.0,
                agent=agent_trace,
                eval_output=(stdout + "\n" + stderr)[-4000:],
                error=f"Evaluator exited with code {proc.returncode}",
            )

        correctness_passed = bool(payload.get("correctness_passed", False))
        correctness_score = float(payload.get("correctness_score", 100.0 if correctness_passed else 0.0))
        skipped = bool(payload.get("skipped", False))
        skip_reason = payload.get("skip_reason")

        # Merge any extra evaluator-side hygiene penalties (e.g., clippy/vet/tsc warnings).
        extra_findings = payload.get("hygiene_findings", [])
        extra_penalty = float(payload.get("hygiene_penalty", 0.0))
        if extra_findings or extra_penalty > 0:
            hygiene = HygieneReport(
                passed=hygiene.passed and not extra_findings,
                penalty=round(min(40.0, hygiene.penalty + extra_penalty), 2),
                findings=hygiene.findings + list(extra_findings),
                changed_files=hygiene.changed_files,
                lines_added=hygiene.lines_added,
                lines_removed=hygiene.lines_removed,
            )

        perf_obj: PerfMeasurement | None = None
        perf_score: float | None = None
        if task.perf is not None and payload.get("perf"):
            perf_obj = PerfMeasurement(**payload["perf"])
            if correctness_passed and not skipped:
                perf_score = compute_perf_score(perf_obj, task.perf)
            else:
                perf_score = 0.0
        elif task.perf is not None:
            perf_score = 0.0

        if skipped:
            final_score = 0.0
        elif task.track == "perf":
            if not correctness_passed:
                final_score = 0.0
            else:
                final_score = round(max(0.0, min(100.0, (perf_score or 0.0) - hygiene.penalty)), 2)
        else:
            if task.strict_gate and not correctness_passed:
                final_score = 0.0
            else:
                final_score = round(max(0.0, min(100.0, correctness_score - hygiene.penalty)), 2)

        return TaskResult(
            task_id=task.id,
            title=task.title,
            track=task.track,
            axis=task.axis,
            language=task.language,
            weight=task.weight,
            correctness_passed=correctness_passed,
            correctness_score=round(correctness_score, 2),
            perf_score=perf_score,
            hygiene=hygiene,
            final_score=final_score,
            skipped=skipped,
            skip_reason=skip_reason,
            perf=perf_obj,
            agent=agent_trace,
            eval_output=str(payload.get("summary", "")) or (stdout + "\n" + stderr)[-2000:],
            error=payload.get("error"),
            details=payload.get("details", {}),
        )
