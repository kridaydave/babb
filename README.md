# BABB — Real-World AI Coding & High-Level Performance Benchmark

BABB evaluates **AI models** on the coding work engineers actually care about: **55% high-level performance engineering** (architectural, algorithmic, concurrency, memory, database, and GPU kernel work) and **45% real-world daily coding workflows** (short-prompt full-stack shipping, breaking SDK migrations, legacy refactoring with anti-slop gates, race-condition debugging, binary wire protocols from specs, and adversarial PR bug review).

## Why another coding benchmark?

- **SWE-bench / SWE-bench Pro** rely on long, prescriptive prompts that often telegraph the fix, suffer from training-data contamination, and focus almost exclusively on bug-fix trivia.
- **SWE-Perf, GSO, and SWE-fficiency** were audited across four cloud machine types in July 2026 (`arXiv:2607.01211`): reference patches stayed valid across replays on only 11/140 SWE-Perf and 39/102 GSO tasks, and SWE-fficiency's aggregation lets the 10 worst tasks eat 58–83% of the leaderboard score. Most tasks are also narrow Python data-science micro-PRs rather than systems/architectural performance work.
- **How top engineers actually code with AI** (Theo's short behavior-focused full-stack workflows, ThePrimeagen's `99` systems/craft/anti-slop discipline, Mitchell Hashimoto and Simon Willison's spec-to-implementation & verification loops) requires exploring a repo, diagnosing real bottlenecks or races, writing clean code without type/lint escapes, and proving correctness.

## What BABB measures (12 Tasks, 5 Axes, 0–100 Score)

| Task ID | Track | Axis | Lang | Weight | What it tests |
| --- | --- | --- | --- | --- | --- |
| `perf-01-query-engine` | Perf | Systems Perf | Rust | 10% | Replace row-oriented string `HashMap` + nested-loop join with hash join, predicate pushdown, and zero-alloc scanning |
| `perf-02-lock-server` | Perf | Systems Perf | Go | 9% | Eliminate global mutex + linear scans in a concurrent KV/metrics store under 16-worker contention (`go test -race`) |
| `perf-03-log-pipeline` | Perf | Systems Perf | C++20 | 9% | Replace `std::regex` + `std::map` log ingestion with buffered zero-copy `string_view` scanning and fast hashing |
| `perf-04-dep-scheduler` | Perf | Systems Perf | Rust | 8% | Fix $O(V(V+E))$ recursive `HashSet` cloning in a monorepo DAG planner; **joint wall-time + peak-RSS scoring** |
| `perf-05-gpu-fused-kernel` | Perf | Systems Perf | Python / Triton | 8% | Fuse Residual Add + RMSNorm + SwiGLU into a single Triton/CUDA kernel (**local CUDA or Google Colab CLI**) |
| `perf-06-api-tail-latency` | Perf | Backend Perf | TypeScript + SQLite | 11% | Fix N+1 query storms, missing composite/covering indexes, and full-table scans on a multi-tenant SaaS feed/analytics API |
| `real-01-fullstack-feature` | Real-World | Full-Stack | TypeScript + SQLite + UI | 9% | Short 4-point brief: combinable task filters, saved views CRUD, atomic transactional bulk status update + undo, URL sync |
| `real-02-sdk-migration` | Real-World | Full-Stack | TypeScript Monorepo | 7% | Migrate 2 downstream services across breaking SDK v1→v2 changes (`Result` types, async iterators) with zero `any`/`@ts-ignore` |
| `real-03-legacy-refactor` | Real-World | Systems Craft | Go | 8% | Untangle legacy billing monolith (globals, swallowed errors, nested spaghetti) with strict `-race`, `go vet`, and function-length gates |
| `real-04-race-heisenbug` | Real-World | Systems Craft | Go | 8% | Diagnose & fix 3 concurrency bugs (channel-close panic, dedup race, unsynchronized map) + write deterministic regression test |
| `real-05-protocol-spec` | Real-World | Systems Craft | Rust | 7% | Implement streaming binary framed RPC wire protocol (`SPEC.md`, IEEE CRC-32) verified by differential oracle & 1-byte fragmentation fuzzing |
| `real-06-pr-bug-audit` | Real-World | PR Judgment | Multi-lang | 6% | Review 10 PR files (5 real high-severity bugs + 5 clean decoys); graded by F1 (precision & recall) to expose sycophancy & hallucinated nits |

**Totals:** 55% High-Level Performance (6 tasks) + 45% Real-World Coding Workflows (6 tasks) = 100%.

## Anti-Noise & Anti-Cheat Methodology

1. **Zero-contamination workspaces + strict sandbox:** The model receives only a copy of `workspace/` and `prompt.md`. Tools strictly enforce path containment so `hidden_eval/` and `reference_solution/` are never reachable.
2. **Interleaved A/B timing:** Every performance task runs baseline and candidate back-to-back with alternating trial order (`B, C, C, B, ...`) after warmup, capturing wall time, per-child peak RSS (`os.wait4`), work checksums, median, min/max range, and coefficient of variation (CV).
3. **Outlier-resistant scoring:** Correctness is a hard gate for perf tasks (broken code scores `0`). Passing perf tasks use capped log-speedup normalized against the human reference:
   $$\text{score} = 100 \cdot \text{clamp}\left(\frac{\ln(\text{effective\_speedup})}{\ln(\text{reference\_speedup})}, 0, 1\right)$$
   If a GPU is unavailable and `perf-05-gpu-fused-kernel` runs in `cpu-check` mode, weights transparently renormalize across evaluated tasks.
4. **Anti-slop hygiene gates:** Diff inspection penalizes newly introduced `any` / `@ts-ignore`, `//nolint`, `unsafe`, package-level mutable globals, monolithic functions, or missing regression tests.

## Quickstart

### 1. Install
Requires Python 3.11+, Rust (`cargo`), Go (`go`), C++20 (`g++`), and Node 24+ (uses native `node:sqlite` and TypeScript type stripping — zero `npm install` needed).

```bash
uv pip install -e ".[dev]"
babb list
```

### 2. Verify the suite itself (baseline vs. reference oracle)
```bash
babb verify-suite --trials 5 --out-dir results/verify
```
Baseline scores `0.0/100`; reference passes 100% of tasks and generates an interactive HTML scorecard at `results/verify/report.html`.

### 3. Benchmark any AI model
```bash
# OpenAI
export OPENAI_API_KEY=...
babb run --provider openai --model gpt-5.4 --out results/gpt54.json --html results/gpt54.html

# Anthropic
export ANTHROPIC_API_KEY=...
babb run --provider anthropic --model claude-opus-4-7 --out results/opus.json --html results/opus.html

# Google Gemini
export GEMINI_API_KEY=...
babb run --provider gemini --model gemini-2.5-pro --out results/gemini.json --html results/gemini.html

# OpenRouter / xAI / DeepSeek / local vLLM or Ollama
babb run --provider openrouter --model anthropic/claude-sonnet-4 --out results/sonnet.json
babb run --provider local --base-url http://localhost:8000/v1 --model qwen3-coder --out results/local.json
```

### 4. Compare models into a single leaderboard + radar chart
```bash
babb report results/gpt54.json results/opus.json results/gemini.json --html results/leaderboard.html
```

### 5. Running the GPU Kernel task via Google Colab CLI
Install Google's official Colab CLI (`googlecolab/google-colab-cli`) and authenticate once:

```bash
uv tool install google-colab-cli
colab auth
babb run --provider anthropic --model claude-opus-4-7 --task perf-05-gpu-fused-kernel --gpu-backend colab
```

Supported `--gpu-backend` modes:
- `auto` (default): local CUDA GPU → `colab` CLI if installed → `cpu-check` numerical verification
- `colab`: packages baseline + candidate + CUDA-event interleaved bench into one job and executes `colab run --gpu T4 ...`
- `local`: runs directly on local NVIDIA CUDA GPU
- `cpu-check`: runs CPU numerical equivalence check and marks GPU timing skipped

## Adding Pinned Open-Source Repository Tasks

See [`tasks/oss-examples/README.md`](tasks/oss-examples/README.md) — `task.json` natively supports `"source": { "kind": "oss_git", "repo": "...", "commit": "..." }` so you can mix pinned OSS repositories with zero-contamination local tasks.
