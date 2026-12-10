from __future__ import annotations

import json
import tempfile
from pathlib import Path

from babb.agent.loop import run_model_on_task
from babb.agent.providers import ModelResponse, ToolCall
from babb.agent.tools import WorkspaceSandbox
from babb.eval.hygiene import check_hygiene
from babb.eval.runner import evaluate_candidate
from babb.eval.scoring import aggregate_scores, compute_perf_score
from babb.registry import default_tasks_dir, discover_tasks, materialize_workspace
from babb.report.html import render_html_report
from babb.schema import BenchmarkRun, HygieneReport, PerfMeasurement, PerfSpec, TaskResult


def test_task_registry_and_weights():
    # Default main suite: BABB v2.2 (Hell Mode, 8 tasks, 55/45 split)
    v2_tasks = discover_tasks()
    assert len(v2_tasks) == 8
    assert sum(t.weight for t in v2_tasks) == 100.0
    assert sum(t.weight for t in v2_tasks if t.track == "perf") == 55.0
    assert sum(t.weight for t in v2_tasks if t.track == "real_world") == 45.0
    for t in v2_tasks:
        assert t.strict_gate, f"v2 task {t.id} must use strict_gate"
        assert t.prompt_path.exists(), f"Missing prompt for {t.id}"
        assert t.workspace_dir.exists(), f"Missing workspace for {t.id}"
        assert (t.hidden_eval_dir / "evaluate.py").exists(), f"Missing evaluate.py for {t.id}"
        assert t.reference_dir.exists(), f"Missing reference_solution for {t.id}"

    # Legacy archived v1 suite (12 tasks, 55/45 split)
    v1_tasks = discover_tasks(default_tasks_dir("v1"))
    assert len(v1_tasks) == 12
    assert sum(t.weight for t in v1_tasks) == 100.0
    assert sum(t.weight for t in v1_tasks if t.track == "perf") == 55.0
    assert sum(t.weight for t in v1_tasks if t.track == "real_world") == 45.0


def test_sandbox_blocks_path_escape():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        root.mkdir()
        (root / "ok.txt").write_text("hello", encoding="utf-8")
        secret = Path(td) / "secret.txt"
        secret.write_text("TOP_SECRET", encoding="utf-8")

        sb = WorkspaceSandbox(root)
        out, done = sb.execute("read_file", {"path": "ok.txt"})
        assert "hello" in out and not done

        esc, _ = sb.execute("read_file", {"path": "../secret.txt"})
        assert "PermissionError" in esc and "TOP_SECRET" not in esc


def test_capped_log_speedup_scoring_and_skip_renorm():
    spec = PerfSpec(reference_speedup=20.0, min_valid_speedup=1.25)
    m_noise = PerfMeasurement(100, 90, [95, 105], [85, 95], 0.03, 0.03, 1.11, effective_speedup=1.11)
    assert compute_perf_score(m_noise, spec) == 0.0

    m_mid = PerfMeasurement(100, 20, [99, 101], [19, 21], 0.01, 0.02, 5.0, effective_speedup=5.0)
    sc_mid = compute_perf_score(m_mid, spec)
    assert 50.0 < sc_mid < 60.0

    # Extreme 500x outlier must still cap cleanly at 100.0 (fixing SWE-fficiency distortion)
    m_huge = PerfMeasurement(1000, 2, [990, 1010], [1.9, 2.1], 0.01, 0.02, 500.0, effective_speedup=500.0)
    assert compute_perf_score(m_huge, spec) == 100.0

    hyg = HygieneReport(passed=True, penalty=0.0)
    r1 = TaskResult("t1", "T1", "perf", "systems_perf", "rust", 10.0, True, 100.0, 80.0, hyg, 80.0)
    r2 = TaskResult("t2", "T2", "perf", "systems_perf", "python-gpu", 10.0, True, 100.0, None, hyg, 0.0, skipped=True, skip_reason="no_gpu")
    r3 = TaskResult("t3", "T3", "real_world", "systems_craft", "go", 10.0, True, 100.0, None, hyg, 100.0)
    agg = aggregate_scores([r1, r2, r3])
    assert agg["overall_score"] == 90.0
    assert agg["perf_track_score"] == 80.0
    assert agg["real_world_track_score"] == 100.0


def test_hygiene_checks_only_added_lines():
    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "base"
        cand = Path(td) / "cand"
        base.mkdir()
        cand.mkdir()
        (base / "a.ts").write_text("const old: any = 1;\nexport const x = 2;\n", encoding="utf-8")
        (cand / "a.ts").write_text("const old: any = 1;\nexport const x = 3;\n", encoding="utf-8")
        rules = {"forbidden_patterns": [{"pattern": r":\s*any\b", "label": "any", "penalty": 10}]}
        # Pre-existing `any` in untouched line should NOT trigger penalty
        rep_clean = check_hygiene(base, cand, rules)
        assert rep_clean.passed and rep_clean.penalty == 0.0

        # Newly added `any` MUST trigger penalty
        (cand / "a.ts").write_text("const old: any = 1;\nexport const x: any = 3;\n", encoding="utf-8")
        rep_bad = check_hygiene(base, cand, rules)
        assert not rep_bad.passed and rep_bad.penalty == 10.0


class _MockProvider:
    def __init__(self, steps: list[ModelResponse]) -> None:
        self.model = "mock-coder-1"
        self.provider = "mock"
        self._steps = list(steps)

    def chat(self, system_prompt, messages, tools):
        return self._steps.pop(0)


def test_mock_agent_loop_end_to_end_and_html_report():
    tasks = {t.id: t for t in discover_tasks()}
    task = tasks["hell-real-04-smt-dpllt-solver"]
    ref_solver = (task.reference_dir / "smt" / "solver.py").read_text(encoding="utf-8")

    mock = _MockProvider([
        ModelResponse(
            tool_calls=[ToolCall("c1", "list_files", {})],
            prompt_tokens=100,
            completion_tokens=20,
        ),
        ModelResponse(
            tool_calls=[ToolCall("c2", "write_file", {"path": "smt/solver.py", "content": ref_solver})],
            prompt_tokens=200,
            completion_tokens=150,
        ),
        ModelResponse(
            tool_calls=[ToolCall("c3", "finish", {"summary": "Implemented QF_UFIDL DPLL(T) solver."})],
            prompt_tokens=250,
            completion_tokens=30,
        ),
    ])

    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws"
        materialize_workspace(task, ws)
        trace = run_model_on_task(task, ws, mock, max_turns=10)  # type: ignore[arg-type]
        assert trace.stop_reason == "finished"
        assert trace.turns == 3
        assert trace.prompt_tokens == 550

        res = evaluate_candidate(task, ws, gpu_backend="cpu-check", agent_trace=trace)
        assert res.correctness_passed
        assert res.final_score == 100.0

        run = BenchmarkRun(
            run_id="mock_1",
            label="MockModel",
            model="mock-coder-1",
            provider="mock",
            timestamp="20261209T150000Z",
            machine={"cpu_count": 4, "platform": "linux"},
            overall_score=100.0,
            perf_track_score=0.0,
            real_world_track_score=100.0,
            axis_scores={"engineering_judgment": 100.0},
            pass_rate=100.0,
            total_tokens=750,
            total_cost_usd=0.0,
            total_seconds=0.5,
            results=[res],
        )
        html_out = render_html_report([run], Path(td) / "report.html")
        content = html_out.read_text(encoding="utf-8")
        assert "MockModel" in content and "<svg" in content and "hell-real-04-smt-dpllt-solver" in content
