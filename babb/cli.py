from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from babb.agent.loop import run_model_on_task
from babb.agent.providers import ModelProvider
from babb.eval.runner import evaluate_candidate
from babb.eval.scoring import aggregate_scores
from babb.registry import default_tasks_dir, discover_tasks, materialize_workspace
from babb.report.html import render_html_report
from babb.report.terminal import format_leaderboard, format_run_table
from babb.schema import AgentTrace, BenchmarkRun, GpuBackend, HygieneReport, PerfMeasurement, TaskResult, TaskSpec


def _machine_info() -> dict[str, Any]:
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count() or 1,
        "python": platform.python_version(),
    }


def _select_tasks(tasks: list[TaskSpec], ids: list[str] | None, track: str | None) -> list[TaskSpec]:
    selected = tasks
    if track and track != "all":
        selected = [t for t in selected if t.track == track]
    if ids:
        wanted = set(ids)
        selected = [t for t in selected if t.id in wanted]
        missing = wanted - {t.id for t in selected}
        if missing:
            raise SystemExit(f"Unknown task id(s): {', '.join(sorted(missing))}")
    return selected


def _build_run(
    label: str,
    model: str,
    provider: str,
    results: list[TaskResult],
    total_seconds: float,
) -> BenchmarkRun:
    agg = aggregate_scores(results)
    total_tokens = sum(
        (r.agent.prompt_tokens + r.agent.completion_tokens) for r in results if r.agent is not None
    )
    total_cost = round(sum((r.agent.estimated_cost_usd) for r in results if r.agent is not None), 4)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return BenchmarkRun(
        run_id=f"{label}_{ts}",
        label=label,
        model=model,
        provider=provider,
        timestamp=ts,
        machine=_machine_info(),
        overall_score=float(agg["overall_score"]),
        perf_track_score=float(agg["perf_track_score"]),
        real_world_track_score=float(agg["real_world_track_score"]),
        axis_scores=dict(agg["axis_scores"]),  # type: ignore[arg-type]
        pass_rate=float(agg["pass_rate"]),
        total_tokens=total_tokens,
        total_cost_usd=total_cost,
        total_seconds=round(total_seconds, 2),
        results=results,
    )


def _load_run_json(path: Path) -> BenchmarkRun:
    raw = json.loads(path.read_text(encoding="utf-8"))
    results: list[TaskResult] = []
    for item in raw["results"]:
        hyg = HygieneReport(**item["hygiene"])
        perf = PerfMeasurement(**item["perf"]) if item.get("perf") else None
        agent = AgentTrace(**item["agent"]) if item.get("agent") else None
        results.append(
            TaskResult(
                task_id=item["task_id"],
                title=item["title"],
                track=item["track"],
                axis=item["axis"],
                language=item["language"],
                weight=item["weight"],
                correctness_passed=item["correctness_passed"],
                correctness_score=item["correctness_score"],
                perf_score=item["perf_score"],
                hygiene=hyg,
                final_score=item["final_score"],
                skipped=item.get("skipped", False),
                skip_reason=item.get("skip_reason"),
                perf=perf,
                agent=agent,
                eval_output=item.get("eval_output", ""),
                error=item.get("error"),
                details=item.get("details", {}),
            )
        )
    return BenchmarkRun(
        run_id=raw["run_id"],
        label=raw["label"],
        model=raw["model"],
        provider=raw["provider"],
        timestamp=raw["timestamp"],
        machine=raw.get("machine", {}),
        overall_score=raw["overall_score"],
        perf_track_score=raw["perf_track_score"],
        real_world_track_score=raw["real_world_track_score"],
        axis_scores=raw.get("axis_scores", {}),
        pass_rate=raw.get("pass_rate", 0.0),
        total_tokens=raw.get("total_tokens", 0),
        total_cost_usd=raw.get("total_cost_usd", 0.0),
        total_seconds=raw.get("total_seconds", 0.0),
        results=results,
    )


def cmd_list(args: argparse.Namespace) -> int:
    tasks = _select_tasks(discover_tasks(default_tasks_dir(args.suite)), None, args.track)
    hdr = f"{'ID':<27} {'Track':<10} {'Axis':<20} {'Lang':<11} {'Wt':>4}  Title"
    print(hdr)
    print("-" * (len(hdr) + 30))
    for t in tasks:
        print(f"{t.id:<27} {t.track:<10} {t.axis:<20} {t.language:<11} {t.weight:3.0f}%  {t.title}")
    print(f"\nTotal tasks: {len(tasks)} | Total weight: {sum(t.weight for t in tasks):.0f}%")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    import time

    tasks = _select_tasks(discover_tasks(default_tasks_dir(args.suite)), args.task, args.track)
    provider = ModelProvider(
        provider=args.provider,
        model=args.model,
        base_url=args.base_url,
        temperature=args.temperature,
    )
    results: list[TaskResult] = []
    t0 = time.monotonic()
    for task in tasks:
        print(f"[babb] Running {args.provider}/{args.model} on {task.id}...", file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(prefix=f"babb_agent_{task.id}_") as td:
            work_dir = Path(td) / "workspace"
            materialize_workspace(task, work_dir)
            trace = run_model_on_task(
                task,
                work_dir,
                provider,
                max_turns=args.max_turns,
                timeout_seconds=args.timeout or task.timeout_seconds,
            )
            res = evaluate_candidate(
                task,
                work_dir,
                gpu_backend=args.gpu_backend,
                agent_trace=trace,
                paired_trials_override=args.trials,
            )
            results.append(res)
            print(
                f"  -> {task.id}: score={res.final_score:.1f} pass={res.correctness_passed} "
                f"turns={trace.turns} time={trace.elapsed_seconds:.1f}s",
                file=sys.stderr,
                flush=True,
            )
    run = _build_run(args.label or args.model, args.model, args.provider, results, time.monotonic() - t0)
    print(format_run_table(run))
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(run.to_dict(), indent=2), encoding="utf-8")
        print(f"Saved JSON results to {out_path}")
    if args.html:
        html_path = render_html_report([run], Path(args.html))
        print(f"Saved HTML report to {html_path}")
    return 0


def cmd_verify_suite(args: argparse.Namespace) -> int:
    import time

    tasks = _select_tasks(discover_tasks(default_tasks_dir(args.suite)), args.task, args.track)
    gpu_backend: GpuBackend = args.gpu_backend

    def _run_mode(mode: str) -> BenchmarkRun:
        results: list[TaskResult] = []
        t0 = time.monotonic()
        for task in tasks:
            with tempfile.TemporaryDirectory(prefix=f"babb_verify_{mode}_{task.id}_") as td:
                cand_dir = Path(td) / "candidate"
                if mode == "baseline":
                    materialize_workspace(task, cand_dir)
                else:
                    shutil.copytree(
                        task.reference_dir,
                        cand_dir,
                        ignore=shutil.ignore_patterns("target", "node_modules", "__pycache__"),
                    )
                res = evaluate_candidate(
                    task,
                    cand_dir,
                    gpu_backend=gpu_backend,
                    paired_trials_override=args.trials,
                )
                results.append(res)
                print(
                    f"[verify:{mode}] {task.id:<27} pass={str(res.correctness_passed):<5} "
                    f"score={res.final_score:5.1f}"
                    + (f" speedup={res.perf.effective_speedup:.2f}x" if res.perf else "")
                    + (f" SKIP({res.skip_reason})" if res.skipped else ""),
                    file=sys.stderr,
                    flush=True,
                )
        return _build_run(mode, mode, "oracle", results, time.monotonic() - t0)

    runs: list[BenchmarkRun] = []
    if args.mode in ("both", "baseline"):
        base_run = _run_mode("baseline")
        print(format_run_table(base_run))
        runs.append(base_run)
    if args.mode in ("both", "reference"):
        ref_run = _run_mode("reference")
        print(format_run_table(ref_run))
        runs.append(ref_run)

    if args.out_dir:
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        for r in runs:
            (out_dir / f"{r.label}.json").write_text(json.dumps(r.to_dict(), indent=2), encoding="utf-8")
        render_html_report(runs, out_dir / "report.html")
        print(f"Wrote verification artifacts + HTML report to {out_dir}")

    if args.mode in ("both", "reference"):
        ref = [r for r in runs if r.label == "reference"][0]
        failed = [x.task_id for x in ref.results if not x.skipped and (not x.correctness_passed or x.final_score < 70.0)]
        if failed:
            print(f"ERROR: Reference verification failed on: {', '.join(failed)}", file=sys.stderr)
            return 1
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    runs = [_load_run_json(Path(p)) for p in args.inputs]
    print(format_leaderboard(runs))
    if args.html:
        render_html_report(runs, Path(args.html))
        print(f"Wrote HTML report to {args.html}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="babb", description="BABB — Real-World AI Coding & Perf Benchmark")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="List benchmark tasks and weights")
    p_list.add_argument("--suite", choices=["v2", "v1"], default="v2", help="v2 (default, BABB v2.2 Hell Mode) or v1 (legacy saturated archive)")
    p_list.add_argument("--track", choices=["all", "perf", "real_world"], default="all")
    p_list.set_defaults(func=cmd_list)

    p_run = sub.add_parser("run", help="Benchmark an AI model across tasks")
    p_run.add_argument("--suite", choices=["v2", "v1"], default="v2", help="v2 (default, BABB v2.2 Hell Mode) or v1 (legacy saturated archive)")
    p_run.add_argument("--provider", required=True, choices=["openai", "anthropic", "gemini", "openrouter", "xai", "deepseek", "local"])
    p_run.add_argument("--model", required=True, help="Model identifier, e.g. gpt-5.5, claude-opus-4-7, gemini-2.5-pro")
    p_run.add_argument("--label", help="Display label for reports")
    p_run.add_argument("--base-url", help="Optional custom API base URL")
    p_run.add_argument("--track", choices=["all", "perf", "real_world"], default="all")
    p_run.add_argument("--task", action="append", help="Specific task id(s) to run")
    p_run.add_argument("--max-turns", type=int, default=40)
    p_run.add_argument("--timeout", type=int, help="Override per-task timeout seconds")
    p_run.add_argument("--temperature", type=float, default=0.0)
    p_run.add_argument("--gpu-backend", choices=["auto", "local", "colab", "cpu-check"], default="auto")
    p_run.add_argument("--trials", type=int, help="Override interleaved A/B perf trial count")
    p_run.add_argument("--out", help="Write JSON result file")
    p_run.add_argument("--html", help="Write self-contained HTML scorecard")
    p_run.set_defaults(func=cmd_run)

    p_ver = sub.add_parser("verify-suite", help="Verify baseline vs reference solutions end-to-end")
    p_ver.add_argument("--suite", choices=["v2", "v1"], default="v2", help="v2 (default, BABB v2.2 Hell Mode) or v1 (legacy saturated archive)")
    p_ver.add_argument("--mode", choices=["both", "baseline", "reference"], default="both")
    p_ver.add_argument("--track", choices=["all", "perf", "real_world"], default="all")
    p_ver.add_argument("--task", action="append")
    p_ver.add_argument("--gpu-backend", choices=["auto", "local", "colab", "cpu-check"], default="auto")
    p_ver.add_argument("--trials", type=int, default=5)
    p_ver.add_argument("--out-dir", help="Save verification JSONs + HTML report")
    p_ver.set_defaults(func=cmd_verify_suite)

    p_rep = sub.add_parser("report", help="Compare one or more saved JSON runs into a leaderboard + HTML report")
    p_rep.add_argument("inputs", nargs="+", help="Paths to saved run JSON files")
    p_rep.add_argument("--html", help="Output HTML report path")
    p_rep.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
