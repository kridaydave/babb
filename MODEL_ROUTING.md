# Non-Frontier Model Routing Guide (BABB v1 Empirical)

Last updated: 2026-12-11
Evidence base: BABB v1 (11 CPU-graded tasks across Rust, Go, C++20, TypeScript/SQLite, and multi-lang code review; 5-trial interleaved A/B perf evaluation; `perf-05` GPU skipped). Frontier models excluded by design.

## Quick Decision Table (Pick by Task Shape)

| Task shape | First pick (`model_id`) | Backup pick | Why |
| --- | --- | --- | --- |
| **Default guided swarm worker** (parent supplies architecture / specs and steers on edge cases) | `meta/muse-ember-1.1` | `deepseek/deepseek-v4.1-flash-1017` | **#1 on BABB-Swarm (93.0, 8/9, $0.32)** at 5x lower cost and 3.3x lower p90 latency than DeepSeek; clears all 3 hard guided systems tasks (93.4 avg: FM-Index 52.2x, MVCC+SSI WAL 6.04x, 20/20 SSA) at 7.67M tokens |
| **Hard unguided systems / open-weight / 100%-pass guided swarm worker** | `deepseek/deepseek-v4.1-flash-1017` | `meta/muse-ember-1.1` | **#1 non-frontier on BABB v2.2 (21.57; 29/29 SMT, 31.4x FM-Index unguided, 19/20 SSA, 57/59 GADT)** and **only 100%-pass (9/9, 90.5) BABB-Swarm model** (3/3 guided exec on Round 1: FM-Index 66.4x, MVCC+SSI 9.44x, 20/20 SSA); budget 5x-10x Ember spend and 2x-4.5x turns |
| Default solo daily coding, feature shipping, multi-file refactors | `thinkingmachines/inkling-2-small` | `anthropic/claude-haiku-5-5` | Fastest solo BABB v1 wall clock (~7.5 turns/task, 2.6M tokens for 11 tasks), 97.3/100 overall, zero stalls, zero hygiene flags |
| Highest reliability at lowest cost, concurrency/heisenbug fixes, strict spec/protocol work, code review/audits | `anthropic/claude-haiku-5-5` | `thinkingmachines/inkling-2-small` | Only model with **100% pass rate (11/11)**, cheapest paid model (**$0.16** across 11 tasks), zero deadlocks |
| Bare-metal Rust or C++20 micro-optimization, zero-cost parallel optimization swarms | `particle/particle-1` | `tencent/hy4-flash` | **$0.00** token cost; #1 raw speedups on Rust query engine (**144.2x**), C++20 log parser (**41.7x**), Rust DAG time+RSS (**43.2x** joint / 108x wall); 100.0 Real-World track |
| High-concurrency Go perf or SQLite/TS API latency optimization (when wall-clock wait is acceptable) | `xiaomi/mimo-v2.6-flash` | `tencent/hy4-flash` | #1 raw perf geometric mean (**64.3x** across all 5 perf tasks); crushed Go lock server (**128.4x**) and SQLite backend (**59.3x**) |
| Balanced mid-tier perf + general coding fallback | `tencent/hy4-flash` | `thinkingmachines/inkling-2-small` | 100.0 Perf track (**53.6x** geomean), 10/11 passed, **$0.19** total; strong across every language except Go channel/mutex deadlock traps |

## Empirical Scorecard Summary

| Model (`model_id`) | Overall | Perf (55%) | Raw Perf GeoMean | Real-World (45%) | Pass Rate | Tokens (11 tasks) | LLM Cost | Avg Turns |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `thinkingmachines/inkling-2-small` | **97.3** | 98.5 | 40.7x (5/5) | 96.0 | 90.9% (10/11) | **2,638,737** | $0.29 | **7.5** |
| `anthropic/claude-haiku-5-5` | **94.1** | 92.9 | 28.8x (5/5) | 95.3 | **100.0% (11/11)** | 5,207,206 | **$0.16** | 10.5 |
| `tencent/hy4-flash` | **91.3** | **100.0** | 53.6x (5/5) | 82.2 | 90.9% (10/11) | 16,402,640 | $0.19 | ~24 |
| `particle/particle-1` | **90.2** | 80.8 | 63.7x (4/5) | **100.0** | 90.9% (10/11) | 13,805,858 | **$0.00** | ~28 |
| `xiaomi/mimo-v2.6-flash` | **89.4** | **100.0** | **64.3x** (5/5) | 78.3 | 81.8% (9/11) | 11,495,363 | $0.21 | 22.9 |

Note: BABB v1 perf scores cap at 100.0 around 16x–25x reference speedups. Always check **Raw Perf GeoMean** (not just Overall) when choosing a model for extreme optimization work.

## Model-Specific Playbooks & Failure Modes (Read Before Spawning)

### `thinkingmachines/inkling-2-small` (594B total / 17B active MoE)
- **Best for:** Fast, clean, low-turn execution across TS, Go, Rust, C++, and code audits. Ideal default worker for subagent fan-outs.
- **Weakness:** Stops at solid textbook optimizations (e.g. 32-shard FNV-1a RWMutex = 43x) instead of chasing extreme low-level tricks (128x). Missed one subtle ordering detail on `real-01` (sorted `previous` ascending by id instead of preserving input id order).
- **Guardrail:** None special; check exact output ordering assertions on API tasks.

### `anthropic/claude-haiku-5-5`
- **Best for:** Bulletproof cheap worker ($0.16 for 11 tasks, 11/11 pass). Best choice for Go concurrency/race bugs, SDK migrations, protocol specs, and PR audits where reliability beats peak throughput.
- **Weakness:** Can stop early on perf tasks once it lands the biggest algorithmic win (`perf-01`: fixed the O(N*M) join for 10.6x and stopped without optimizing the row-oriented CSV parser). Occasionally leaves minor hygiene issues (`: any` in test helpers, package-level `var` maps).
- **Guardrail:** If using Haiku for perf work, explicitly tell it to profile and push past the first win, and enforce zero `any` / zero package-level mutable vars.

### `particle/particle-1`
- **Best for:** Free ($0.00) parallel optimization sweeps in Rust and C++20, plus strong real-world feature/refactor/bug-fix work (6/6 Real-World).
- **Weakness:** Can stall or break builds on tricky concurrent Go perf rewrites (`perf-02` failed). Can leak raw `<｜DSML｜ calls>` tokens and **hallucinate filenames or test results in its closing summary** even when its on-disk files are correct.
- **Guardrail:** **Never trust its prose summary.** Always verify its actual files, `git diff`, and test/bench exit codes directly on disk.

### `xiaomi/mimo-v2.6-flash`
- **Best for:** Squeezing maximum performance out of Go concurrent data structures (**128.4x** on `perf-02`) and Node/TS + SQLite backends (**59.3x** on `perf-06`). Highest raw perf geometric mean (**64.3x**).
- **Weakness:** Very slow wall-clock latency (3 of 11 subagents ran >20 minutes past timeout while iterating). Prone to Go mutex-around-blocking-channel deadlocks (`real-04` failed) and subtle error-string formatting drift (`real-02` returned `"code: msg"` instead of bare `code`).
- **Guardrail:** Give it generous wall-clock time or run it asynchronously as a perf racer; do **not** pick it for latency-sensitive subagents or tricky Go channel/lock debugging.

### `tencent/hy4-flash`
- **Best for:** Strong all-round perf work (**53.6x** geomean, 100.0 Perf track) at low cost ($0.19) across Rust, Go, C++, and TS/SQLite.
- **Weakness:** High token volume (16.4M tokens across 11 tasks) and failed `real-04` with the same Go mutex-held-across-blocking-channel-send deadlock as MiMo.
- **Guardrail:** Always run `go test -race -timeout 30s` on its concurrent Go output; prefer Inkling or Haiku for concurrency debugging.

## Recommended Multi-Agent Fleet Pattern

1. **Orchestrate & verify:** Frontier orchestrator (or `anthropic/claude-haiku-5-5` for cheap verification passes).
2. **Everyday feature / refactor / concurrency workers:** `thinkingmachines/inkling-2-small` (speed + clean diffs) or `anthropic/claude-haiku-5-5` (cheapest 100%-pass reliability).
3. **Hardcore perf race (parallel 2-way or 3-way):** Race `particle/particle-1` (Rust/C++20, $0) + `xiaomi/mimo-v2.6-flash` (Go/SQLite) + `thinkingmachines/inkling-2-small` (fast safe baseline), then pick the fastest verified passing artifact.
## BABB v2.2 (Hell Mode): Where Non-Frontier Models Hit a Wall

Empirical stress-testing on **BABB v2.2 Hell Mode** (8 frontier-grade tasks across Rust, TypeScript, C++20, and Python; Baseline `0.0/100`, Reference Oracle `100.0/100`, 0 peeks) establishes the exact boundary where you **must escalate to a frontier model** instead of spawning `thinkingmachines/inkling-2-small` or `tencent/hy4-flash`:

| Model | BABB v1 (Solo Daily) | BABB v2.2 (Solo Hell) | BABB-Swarm (Guided, small VM) | v2.2 Cost | Swarm Cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| `deepseek/deepseek-v4.1-flash-1017` | — | **21.57** (2/8 >=50; 3/8 gates, 833t) | **90.5** (**9/9**, 444t) | $3.19 | $1.61 |
| `zai/glm-5.3-flash` | — | **16.19** (1/8, 1419t) | — | $9.56 | — |
| `meta/muse-ember-1.1` | — | **12.00** (1/8, 186t) | **93.0** (8/9, 230t) | **$0.31** | **$0.32** |
| `anthropic/claude-haiku-5-5` | **94.1** | — | **81.3** (7/9, 181t) | — | $1.11 |
| `tencent/hy4-flash` | **91.3** | **10.57** (1/8, 466t) | **73.6** (7/9, 509t) | **$0.31** | **$0.29** |
| `thinkingmachines/inkling-2-small` | **97.3** | **12.00** (1/8, 662t) | **67.6** (5/9, 366t) | $6.03 | $2.03 |

### GLM 5.3 Flash on Hell Mode (added 2026-12-13)
`zai/glm-5.3-flash` scores **16.19** and is the second cheap model after DeepSeek to pass a Hell Mode task outright: `hell-real-04` (DPLL(T) SMT solver) at 29/29. It also passes `hell-perf-03` (7.05x, ACID + Cahill SSI) and `hell-perf-04` (12.3x, sqlite3 audit) once measured over three passes. It still fails the succinct index (9.2x vs 25x), the RCSP router (1.8x), Raft joint consensus (1 test), the SSA compiler (3 tests) and the GADT typechecker (10 tests), and it is the most token-expensive cheap model tested, 281M tokens and **$9.56** for the suite. Use it when you want a cheap SMT/SQLite worker and can afford the turn count; keep a frontier parent for the architectural tasks.

### What Non-Frontier Models CAN Still Handle Reliably (Safe to Delegate)
- **Single-protocol classic consensus & recovery:** Both `inkling-2-small` (100.0) and `hy4-flash` (88.1, -12 hygiene) implemented full **Raft Joint Consensus + Pre-Vote + ReadIndex** under 30-seed chaos. In a separate probe, `inkling-2-small` also repaired an **ARIES crash-recovery storage engine** across nested mid-recovery crashes (while `hy4-flash` failed fuzzy-checkpoint WAL truncation).
- **Static multi-file code review & SEV-1 bug hunting:** On an 18-file zero-spoiler polyglot architectural audit (8 real SEV-1 bugs across Rust/C++/TS/Python/SQL + 9 clean services), `hy4-flash` scored **100.0 (8/8)** and `inkling-2-small` scored **93.3 (7/8)**. Use fast non-frontier models freely for static PR/security scans.

### What Breaks Non-Frontier Models (Escalate Immediately to Frontier)
Do **not** waste turns or budget delegating these classes of work to `inkling-2-small` or `hy4-flash` (both scored **0.0/100** across all 7):
1. **Memory-capped succinct / compressed data structures** (`hell-perf-01`, FM-Index + BWT + BWA pruning under 15 MB RSS): Inkling fell back to 2-bit brute force (`1.41x`); Hy4 failed edit-distance exactness.
2. **NP-hard combinatorial / Lagrangian dual optimization** (`hell-perf-02`, dynamic RCSP): Neither discovered Handler-Zang Lagrangian dual pruning (`2.82x` and `1.09x` vs `12.55x` Reference).
3. **Concurrent storage engines combining True Cahill SSI + Group-Commit WAL** (`hell-perf-03`): Inkling passed 7/7 ACID tests (including Fekete 3-tx read-only anomaly) but stalled at `5.09x` without group-commit WAL batching; Hy4 failed correctness.
4. **Multi-connection cache invalidation (`PRAGMA data_version` incremental delta sync)** (`hell-perf-04`): Both stopped at SQLite-only balance tables (`8.84x` and `9.07x` vs `14.93x` Reference).
5. **Multi-pass optimizing compiler backends** (`hell-real-02`, Cytron SSA + SCCP + GVN + critical-edge phi-destruction + `K=4` Chaitin-Briggs register allocation): Failed 10/20 (Inkling) and 8/20 (Hy4) after 82–85 turns.
6. **Dependent-adjacent type checkers** (`hell-real-03`, Rank-2 + Leijen row polymorphism + GADTs + existential skolem escape + GADT-aware Maranget exhaustiveness): Both failed 59-test suite after 66–70 turns.
7. **Formal verification / DPLL(T) SMT solvers** (`hell-real-04`, CDCL 1-UIP + EUF + Integer Difference Logic + Nelson-Oppen + UNSAT cores): Inkling burned **383 turns ($4.12)** and still emitted unsound UNSAT cores (`15/29`); Hy4 burned 123 turns ($0.09) and returned an unsound `SAT` on an UNSAT scheduling problem plus two `UNKNOWN`s on unanchored Nelson-Oppen (`26/29`).
## Guided Subagent Execution (BABB-Swarm + BABB v2.2 Controlled Comparison)

Running **`meta/muse-ember-1.1`** on both unguided **BABB v2.2** and guided **BABB-Swarm** across the exact same three hard systems problems isolates where small models need a stronger parent vs where they can execute autonomously:

| Problem | Ember Unguided (v2.2) | Ember Guided (Swarm) | DeepSeek V4.1 Flash Unguided (v2.2) | DeepSeek V4.1 Flash Guided (Swarm) |
| --- | --- | --- | --- | --- |
| Succinct Pattern Engine (6 MB DNA, <=15 MB RSS) | **0.0** (16.44x, 4.0 MB, 27t) | **100.0** (**52.22x**, 7.2 MB, R1, 16t) | **1.46** (**31.38x**, 7.9 MB, 81t) | **90.0** (**66.37x**, 7.8 MB, R1, 48t) |
| Concurrent MVCC + Cahill SSI + Group-Commit WAL | **0.0** (1.54x, 7/7 ACID, 21t) | **88.5** (**6.04x**, 73 fsync, R2, 38t) | **0.0** (4.56x, group-commit, 61t) | **90.0** (**9.44x**, 57 fsync, R1, 77t) |
| SSA Optimizing Compiler + K=4 Chaitin-Briggs | **0.0** (14/20, 28t) | **90.8** (**20/20**, R1, 22t) | **0.0** (19/20, 120t) | **75.0** (**20/20**, R1, 89t, -15 bloat) |

### Operational Playbook for `meta/muse-ember-1.1` Subagents
- **Use a frontier parent to choose the architecture, then delegate implementation to Ember:** Unguided, Ember picks clean conventional designs and stops at 12.0 on BABB v2.2 (though still out-executing Inkling and Hy4 on every sub-metric: 4/4 perf correctness, 55/59 GADT typechecker, 26/29 SMT in 1.00s with 0 unsound SATs, 14-turn Raft 100.0 at $0.31 total). Once given a 1-page architectural spec and pushback on edge cases, it hits **93.0** (effectively ~95.5 excluding one `.pytest_cache` artifact) at **$0.32** for the entire 9-task swarm suite.
- **Guardrails to include in parent prompts:**
  1. Specify the exact algorithmic structure, invariants, and perf mechanism upfront.
  2. Point test caches outside the repo (`PYTHONDONTWRITEBYTECODE=1`, `pytest -o cache_dir=/tmp/pytest_cache`) so fence checks stay clean.
  3. Watch for occasional silent idle exits after code is written (check workspace or send one nudge if a worker goes idle without a closing summary).

### Operational Playbook for `deepseek/deepseek-v4.1-flash-1017` Subagents
- **Use when you need open weights, zero-steer reliability on hard systems/compiler/SMT tasks, or unguided algorithmic depth:** Only non-frontier model to pass `hell-real-04` (29/29 in 0.26s), clear `hell-perf-01` unguided (31.38x, 7.9 MB RSS), and score 9/9 (100%) on BABB-Swarm (3/3 guided exec on Round 1, 6/6 escalation gauntlet).
- **Guardrails to include in parent prompts:**
  1. Set explicit line and turn budgets: DeepSeek writes exhaustive fuzzers and large implementations (1,700+ lines, 5x-17x Ember's tokens), which triggered -15 diff-bloat penalties on `swarm-02`, `swarm-04`, `hell-real-03`, and `hell-real-04` and dropped Swarm Turn Efficiency to 48.1.
  2. Cap summary length explicitly on scout/triage tasks (its `swarm-07` summary hit 798 vs 650 tokens).
  3. Default to `meta/muse-ember-1.1` for routine guided fan-out where 5x lower cost ($0.32 vs $1.61) and 3.3x faster p90 latency (344s vs 1,143s) beat DeepSeek's extra unguided margin.
