from __future__ import annotations

from babb.schema import BenchmarkRun


def format_run_table(run: BenchmarkRun) -> str:
    lines: list[str] = []
    lines.append(f"=== BABB Scorecard: {run.label} ({run.provider}/{run.model}) ===")
    lines.append(
        f"Overall: {run.overall_score:5.1f}/100  |  Perf Track (55%): {run.perf_track_score:5.1f}  |  "
        f"Real-World (45%): {run.real_world_track_score:5.1f}  |  Pass Rate: {run.pass_rate:5.1f}%"
    )
    axis_str = "  |  ".join(f"{k}: {v:.1f}" for k, v in run.axis_scores.items())
    if axis_str:
        lines.append(f"Axes: {axis_str}")
    lines.append("")
    hdr = f"{'Task ID':<27} {'Track':<10} {'Lang':<9} {'Pass':<5} {'Speedup':<10} {'Hygiene':<8} {'Score':>6}"
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for r in run.results:
        if r.skipped:
            spd = f"skip({r.skip_reason or 'n/a'})"
            pass_s = "SKIP"
            hyg = "-"
            sc = "  n/a"
        else:
            pass_s = "PASS" if r.correctness_passed else "FAIL"
            if r.perf is not None:
                spd = f"{r.perf.effective_speedup:.2f}x" + ("!" if r.perf.noisy else "")
            else:
                spd = "-"
            hyg = "clean" if r.hygiene.passed else f"-{r.hygiene.penalty:.0f}pt"
            sc = f"{r.final_score:5.1f}"
        lines.append(f"{r.task_id:<27} {r.track:<10} {r.language:<9} {pass_s:<5} {spd:<10} {hyg:<8} {sc:>6}")
    lines.append("")
    lines.append(
        f"Tokens: {run.total_tokens:,}  |  Time: {run.total_seconds:.1f}s  |  "
        f"Host: {run.machine.get('cpu_count', '?')} cores, {run.machine.get('platform', '?')}"
    )
    return "\n".join(lines)


def format_leaderboard(runs: list[BenchmarkRun]) -> str:
    ranked = sorted(runs, key=lambda r: r.overall_score, reverse=True)
    hdr = f"{'Rank':<5} {'Model / Run':<32} {'Overall':>8} {'Perf(55%)':>10} {'Real(45%)':>10} {'Pass%':>7} {'Time(s)':>8}"
    lines = [hdr, "-" * len(hdr)]
    for idx, r in enumerate(ranked, 1):
        name = f"{r.label} ({r.model})"[:31]
        lines.append(
            f"#{idx:<4} {name:<32} {r.overall_score:8.1f} {r.perf_track_score:10.1f} "
            f"{r.real_world_track_score:10.1f} {r.pass_rate:6.1f}% {r.total_seconds:8.1f}"
        )
    return "\n".join(lines)
