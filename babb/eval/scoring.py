from __future__ import annotations

import math

from babb.schema import PerfMeasurement, PerfSpec, TaskResult


def compute_perf_score(perf: PerfMeasurement, spec: PerfSpec) -> float:
    """Outlier-resistant capped log-speedup score normalized to the task's reference speedup.

    Fixes the arXiv:2607.01211 SWE-fficiency distortion where worst-tail tasks hijack 58-83% of score.
    Returns 0..100 (capped cleanly at 100 at task level so one 500x outlier cannot mask failures elsewhere).
    """
    eff = perf.effective_speedup
    if eff < spec.min_valid_speedup:
        return 0.0
    ref = max(spec.reference_speedup, spec.min_valid_speedup + 0.1)
    if spec.score_curve == "hell":
        floor = max(spec.min_valid_speedup, 1.01)
        frac = (math.log(eff) - math.log(floor)) / (math.log(ref) - math.log(floor))
        clamped = max(0.0, min(1.0, frac))
        return round((clamped ** 1.6) * 100.0, 2)
    raw = math.log(eff) / math.log(ref)
    return round(max(0.0, min(100.0, raw * 100.0)), 2)


def aggregate_scores(results: list[TaskResult]) -> dict[str, object]:
    """Compute overall, per-track, and per-axis weighted scores, transparently renormalizing skipped tasks."""
    active = [r for r in results if not r.skipped]

    def weighted_avg(items: list[TaskResult]) -> float:
        total_w = sum(x.weight for x in items)
        if total_w <= 0:
            return 0.0
        return round(sum(x.final_score * x.weight for x in items) / total_w, 2)

    overall = weighted_avg(active)
    perf_items = [r for r in active if r.track == "perf"]
    rw_items = [r for r in active if r.track == "real_world"]

    axes: dict[str, list[TaskResult]] = {}
    for r in active:
        axes.setdefault(r.axis, []).append(r)

    axis_scores = {ax: weighted_avg(items) for ax, items in sorted(axes.items())}
    passed_count = sum(1 for r in active if r.correctness_passed and r.final_score >= 50.0)
    pass_rate = round((passed_count / len(active) * 100.0), 1) if active else 0.0

    return {
        "overall_score": overall,
        "perf_track_score": weighted_avg(perf_items),
        "real_world_track_score": weighted_avg(rw_items),
        "axis_scores": axis_scores,
        "pass_rate": pass_rate,
    }
