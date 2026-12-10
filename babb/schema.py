from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

Axis = Literal[
    "systems_perf",
    "fullstack_perf",
    "fullstack_shipping",
    "systems_craft",
    "engineering_judgment",
]

Track = Literal["perf", "real_world"]
GpuBackend = Literal["auto", "local", "colab", "cpu-check"]


@dataclass
class TaskSource:
    kind: Literal["local", "oss_git"] = "local"
    repo: str | None = None
    commit: str | None = None
    subdir: str | None = None


@dataclass
class PerfSpec:
    reference_speedup: float
    min_valid_speedup: float = 1.15
    primary_metric: Literal["wall_ms", "p99_ms", "throughput_ops", "joint_time_rss"] = "wall_ms"
    rss_weight: float = 0.0
    warmup_runs: int = 1
    paired_trials: int = 5
    max_cv_warn: float = 0.12
    requires_gpu: bool = False
    colab_gpu: str = "T4"
    score_curve: Literal["log", "hell"] = "log"


@dataclass
class TaskSpec:
    id: str
    title: str
    track: Track
    axis: Axis
    language: str
    weight: float
    summary: str
    inspiration: str
    timeout_seconds: int = 300
    source: TaskSource = field(default_factory=TaskSource)
    perf: PerfSpec | None = None
    hygiene_rules: dict[str, Any] = field(default_factory=dict)
    strict_gate: bool = False
    task_dir: Path = field(default_factory=lambda: Path("."))

    @property
    def prompt_path(self) -> Path:
        return self.task_dir / "prompt.md"

    @property
    def workspace_dir(self) -> Path:
        return self.task_dir / "workspace"

    @property
    def hidden_eval_dir(self) -> Path:
        return self.task_dir / "hidden_eval"

    @property
    def reference_dir(self) -> Path:
        return self.task_dir / "reference_solution"


@dataclass
class PerfMeasurement:
    baseline_median_ms: float
    candidate_median_ms: float
    baseline_range_ms: list[float]
    candidate_range_ms: list[float]
    baseline_cv: float
    candidate_cv: float
    speedup: float
    baseline_rss_kb: int = 0
    candidate_rss_kb: int = 0
    rss_ratio: float = 1.0
    effective_speedup: float = 1.0
    paired_trials: int = 0
    noisy: bool = False
    work_checksum: str = ""
    gpu_backend_used: str | None = None
    skipped_reason: str | None = None
    raw_baseline_ms: list[float] = field(default_factory=list)
    raw_candidate_ms: list[float] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class HygieneReport:
    passed: bool
    penalty: float
    findings: list[str] = field(default_factory=list)
    changed_files: int = 0
    lines_added: int = 0
    lines_removed: int = 0


@dataclass
class AgentTrace:
    model: str
    provider: str
    turns: int = 0
    tool_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    elapsed_seconds: float = 0.0
    estimated_cost_usd: float = 0.0
    stop_reason: str = ""


@dataclass
class TaskResult:
    task_id: str
    title: str
    track: Track
    axis: Axis
    language: str
    weight: float
    correctness_passed: bool
    correctness_score: float
    perf_score: float | None
    hygiene: HygieneReport
    final_score: float
    skipped: bool = False
    skip_reason: str | None = None
    perf: PerfMeasurement | None = None
    agent: AgentTrace | None = None
    eval_output: str = ""
    error: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BenchmarkRun:
    run_id: str
    label: str
    model: str
    provider: str
    timestamp: str
    machine: dict[str, Any]
    overall_score: float
    perf_track_score: float
    real_world_track_score: float
    axis_scores: dict[str, float]
    pass_rate: float
    total_tokens: int
    total_cost_usd: float
    total_seconds: float
    results: list[TaskResult]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
