from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from babb.schema import PerfSpec, TaskSource, TaskSpec


def default_tasks_dir(suite: str = "v2") -> Path:
    base = Path(__file__).resolve().parent.parent
    if suite == "v1":
        return base / "tasks"
    return base / "tasks_v2"


def load_task(task_dir: Path) -> TaskSpec:
    meta_path = task_dir / "task.json"
    raw = json.loads(meta_path.read_text(encoding="utf-8"))
    src_raw = raw.get("source", {})
    source = TaskSource(
        kind=src_raw.get("kind", "local"),
        repo=src_raw.get("repo"),
        commit=src_raw.get("commit"),
        subdir=src_raw.get("subdir"),
    )
    perf_raw = raw.get("perf")
    perf = PerfSpec(**perf_raw) if perf_raw else None
    return TaskSpec(
        id=raw["id"],
        title=raw["title"],
        track=raw["track"],
        axis=raw["axis"],
        language=raw["language"],
        weight=float(raw["weight"]),
        summary=raw["summary"],
        inspiration=raw.get("inspiration", ""),
        timeout_seconds=int(raw.get("timeout_seconds", 300)),
        source=source,
        perf=perf,
        hygiene_rules=raw.get("hygiene_rules", {}),
        strict_gate=bool(raw.get("strict_gate", False)),
        task_dir=task_dir,
    )


def discover_tasks(tasks_dir: Path | None = None) -> list[TaskSpec]:
    root = tasks_dir or default_tasks_dir()
    tasks: list[TaskSpec] = []
    if not root.exists():
        return tasks
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith(".") or child.name == "oss-examples":
            continue
        if (child / "task.json").exists():
            tasks.append(load_task(child))
    return tasks


def materialize_workspace(task: TaskSpec, dest: Path) -> Path:
    """Create a clean, isolated copy of the task workspace for baseline or agent use."""
    if dest.exists():
        shutil.rmtree(dest)
    if task.source.kind == "local":
        shutil.copytree(
            task.workspace_dir,
            dest,
            ignore=shutil.ignore_patterns("target", "node_modules", "__pycache__", ".git"),
        )
        return dest
    if task.source.kind == "oss_git":
        if not task.source.repo or not task.source.commit:
            raise ValueError(f"Task {task.id}: oss_git requires repo and commit")
        clone_dir = dest if not task.source.subdir else dest.parent / f".clone_{task.id}"
        if clone_dir.exists():
            shutil.rmtree(clone_dir)
        subprocess.run(
            ["git", "clone", "--no-checkout", task.source.repo, str(clone_dir)],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "-C", str(clone_dir), "checkout", task.source.commit],
            check=True,
            capture_output=True,
            text=True,
        )
        if task.source.subdir:
            shutil.copytree(clone_dir / task.source.subdir, dest)
            shutil.rmtree(clone_dir)
        else:
            git_meta = dest / ".git"
            if git_meta.exists():
                shutil.rmtree(git_meta)
        return dest
    raise ValueError(f"Unsupported task source kind: {task.source.kind}")
