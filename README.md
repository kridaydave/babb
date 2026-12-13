# BABB v2.2 ("Hell Mode") — Real-World AI Coding & High-Level Performance Benchmark

BABB evaluates AI coding models on genuinely hard systems, performance, and formal engineering work: **55% high-level performance engineering** (succinct compressed data structures under hard RSS caps, NP-hard dynamic routing, concurrent MVCC + Serializable Snapshot Isolation + group-commit WAL, multi-connection live SQLite caching) and **45% real-world deep engineering** (Raft Joint Consensus, SSA optimizing compiler + `K=4` graph-coloring register allocation, Rank-2 + row-polymorphic + GADT typechecker, and `QF_UFIDL` DPLL(T) SMT solving).

**Why v2.2 is now the main suite:** BABB v1 saturated fast non-frontier models at **89.4–97.3 / 100**. BABB v2.2 raises the floor to true principal-engineer problems with strict all-or-nothing correctness gates and steep performance curves—dropping tested non-frontier models from **91–97/100** down to **10.6–21.6/100**, while keeping every spec unambiguous and verified (**Baseline 0.0/100**, **Reference Oracle 100.0/100**). Legacy v1 remains available under `--suite v1`.

---

## Verified BABB v2.2 Leaderboard

All runs verified on 4-core x86_64 Linux with paired interleaved A/B timing, strict isolated workspaces, and **0 transcript peeks** across all 32 evaluated subagents.

| Model | Overall | Perf (55%) | Real-World (45%) | Pass Rate | Total Turns | LLM Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `oracle/reference` | **100.0** | 100.0 | 100.0 | 100.0% (8/8) | - | - |
| `deepseek/deepseek-v4.1-flash-1017` | **21.57** | **0.4** | **47.4** | **25.0%** (2/8; 3/8 gates) | 833 | $3.19 |
| `zai/glm-5.3-flash` | **16.19** | 9.4 | 24.4 | 12.5% (1/8) | 1,419 | $9.56 |
| `meta/muse-ember-1.1` | **12.00** | 0.0 | 26.7 | 12.5% (1/8) | **186** | **$0.31** |
| `thinkingmachines/inkling-2-small` | **12.00** | 0.0 | 26.7 | 12.5% (1/8) | 662 | $6.03 |
| `tencent/hy4-flash` | **10.57** | 0.0 | 23.5 | 12.5% (1/8) | 466 | $0.31 |
| `oracle/baseline` | **0.0** | 0.0 | 0.0 | 0.0% (0/8) | - | - |

GLM 5.3 Flash (added 2026-12-13) is the second cheap model to clear a Hell Mode task, passing `hell-real-04` 29/29. It also passes the MVCC+SSI WAL and SQLite ledger perf gates after three passes, but pays for it with 281M tokens and $9.56 across the suite.

Full per-task failure diagnostics and HTML scorecards live in [benchmarks/babb_v22_hell_redteam_leaderboard.md](benchmarks/babb_v22_hell_redteam_leaderboard.md) and [MODEL_ROUTING.md](MODEL_ROUTING.md).

---

## Main Suite Tasks (BABB v2.2 — 8 Tasks, 4 Languages)

| Task ID | Track | Lang | Wt | Core Engineering Gate | Ref Verified |
| --- | --- | --- | ---: | --- | --- |
| `hell-perf-01-succinct-pattern-engine` | Perf | Rust | 15% | 2-phase exact + Hamming ≤ 2 + Levenshtein ≤ 2 on 6 MB DNA, query Peak RSS ≤ 15,000 KB (`vfork`+`wait4`), ≥ 25× (ref 55×) | **66.19×** (100.0) |
| `hell-perf-02-dynamic-graph-router` | Perf | C++20 | 14% | Dynamic Resource-Constrained Shortest Path (RCSP) + `UPD`/`TOGGLE`, ≥ 7.0× (ref 9.5×) | **12.55×** (100.0) |
| `hell-perf-03-mvcc-wal-store` | Perf | Rust | 14% | Concurrent MVCC + True Cahill SSI (7/7 ACID incl. Fekete 3-tx RO anomaly + `LD_PRELOAD` `fdatasync` ≥ 10), ≥ 6.5× (ref 8.0×) | **11.91×** (100.0) |
| `hell-perf-04-sqlite-ledger-engine` | Perf | TypeScript | 12% | Multi-connection live SQLite ledger + atomic batch + top-K counterparties + fresh `sqlite3` audit, ≥ 11.5× (ref 14.0×) | **14.93×** (100.0) |
| `hell-real-01-raft-consensus` | Real | Rust | 12% | Deterministic Raft + Ongaro Joint Consensus + Pre-Vote + Linearizable `ReadIndex` + Figure 8 + 30-seed chaos | **PASS** (100.0) |
| `hell-real-02-ssa-optimizing-compiler` | Real | TypeScript | 11% | Cytron SSA + SCCP + GVN + DCE + critical-edge phi-destruction + `K=4` Chaitin-Briggs regalloc (20 tests, 0 spills on hot loop) | **PASS** (100.0) |
| `hell-real-03-compiler-typechecker` | Real | TypeScript | 11% | Rank-2 polymorphism + Leijen row-poly + value restriction + GADTs + existential skolem escape + GADT-aware Maranget (59 tests) | **PASS** (100.0) |
| `hell-real-04-smt-dpllt-solver` | Real | Python | 11% | Pure-Python `QF_UFIDL` DPLL(T): CDCL 1-UIP + EUF congruence + Integer Difference Logic + Nelson-Oppen + UNSAT core pruning (29 tests) | **PASS** (100.0) |

---

## Anti-Gaming & Measurement Design

- **Strict All-or-Nothing Gate (`strict_gate: true`):** Partial passes score `0.0`.
- **Steep Hell Performance Curve (`score_curve: "hell"`):** Speedups below `min_valid_speedup` score `0.0`; scores ramp nonlinearly to `100.0` at `reference_speedup` and cap at `100.0` so no single outlier distorts the leaderboard.
- **Paired Interleaved A/B Timing:** Baseline and candidate alternate trial-by-trial on the same machine to cancel thermal and background noise.
- **Real OS-Level Checks:** Query Peak RSS is measured in a minimal `vfork`+`wait4` C wrapper (`rss_wrap`), WAL durability is enforced via an `LD_PRELOAD` `fdatasync`/`fsync` counter, and SQLite durability is audited by a fresh external Python `sqlite3` connection.
- **Diff-Only Hygiene Checks:** Penalties apply only to newly added lines (e.g., `unsafe {}`, `: any`, excessive bloat), never pre-existing workspace code.

---

## Quickstart

```bash
# List main suite tasks (BABB v2.2 Hell Mode is default)
PYTHONPATH=. python3 -m babb.cli list

# Verify Baseline = 0.0 and Reference Oracle = 100.0 end-to-end
PYTHONPATH=. python3 -m babb.cli verify-suite --trials 3 --out-dir benchmarks/verify_v22

# Run a model against BABB v2.2
PYTHONPATH=. python3 -m babb.cli run \
  --provider openrouter \
  --model thinkingmachines/inkling-2-small \
  --out results/inkling.json \
  --html results/inkling.html

# Compare saved JSON runs into a leaderboard + HTML scorecard
PYTHONPATH=. python3 -m babb.cli report results/*.json --html results/leaderboard.html

# Run harness unit tests
PYTHONPATH=. python3 tests/test_babb.py
```

### Accessing the Archived v1 Suite (Saturated)
BABB v1 (12 tasks, 5 non-frontier models scored 89.4–97.3/100) is preserved under `tasks/` and `benchmarks/`:

```bash
PYTHONPATH=. python3 -m babb.cli list --suite v1
PYTHONPATH=. python3 -m babb.cli verify-suite --suite v1
```

| Model (Archived BABB v1) | Overall | Perf (55%) | Raw Perf GeoMean | Real-World (45%) | Pass Rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| `thinkingmachines/inkling-2-small` | **97.3** | 98.5 | 40.7× | 96.0 | 90.9% (10/11) |
| `anthropic/claude-haiku-5-5` | **94.1** | 89.3 | 30.7× | 100.0 | 100.0% (11/11) |
| `tencent/hy4-flash` | **91.3** | 100.0 | 53.6× | 80.7 | 90.9% (10/11) |
| `particle/particle-1` | **90.2** | 82.2 | 56.2× | 100.0 | 90.9% (10/11) |
| `xiaomi/mimo-v2.6-flash` | **89.4** | 100.0 | 64.3× | 76.5 | 81.8% (9/11) |

See [MODEL_ROUTING.md](MODEL_ROUTING.md) for the empirical routing playbook combining BABB v1 and BABB v2.2 findings.
