# Adding Pinned Open-Source Repository Tasks (`oss_git`)

BABB's default 12-task v1 suite uses self-contained, zero-contamination workspaces built from scratch so models cannot memorize historical PRs.

When you also want to benchmark against a pinned open-source repository commit (like a real Rust/Go/TypeScript/Python repo), set `source.kind` to `"oss_git"` in `task.json`:

```json
{
  "id": "oss-perf-example",
  "title": "Pinned OSS Repo Performance Task",
  "track": "perf",
  "axis": "systems_perf",
  "language": "rust",
  "weight": 10,
  "summary": "Optimize hot path in a pinned open-source repository commit.",
  "source": {
    "kind": "oss_git",
    "repo": "https://github.com/owner/repo.git",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "subdir": null
  },
  "perf": {
    "reference_speedup": 5.0,
    "min_valid_speedup": 1.2,
    "primary_metric": "wall_ms",
    "warmup_runs": 1,
    "paired_trials": 5
  }
}
```

Move the folder out of `tasks/oss-examples/` into `tasks/<your-task-id>/` alongside `prompt.md` and `hidden_eval/evaluate.py`, and `babb` will automatically clone, check out the pinned commit, isolate the workspace, and run interleaved A/B evaluation.
