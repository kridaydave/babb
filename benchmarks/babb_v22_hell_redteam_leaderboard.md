# BABB v2.2 (Hell Mode) Verification & Red-Team Leaderboard

- **Date:** 2026-12-10 | **Target ceiling:** `<= 15.0 / 100` for tested non-frontier models
- **Suite Calibration:** Baseline **`0.0/100`** (0/8) | Reference Oracle **`100.0/100`** (8/8)
- **Languages:** Rust (3), TypeScript (3), C++20 (1), Python (1) | **Weights:** 55% Perf / 45% Real-World
- **Integrity Audit:** `0` peeks across all 16 evaluated subagent transcripts

## Overall Leaderboard

| Model | Overall | Perf (55%) | Real-World (45%) | Pass Rate | Total Turns | Total LLM Cost | Peeks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `oracle/reference` | **100.0** | 100.0 | 100.0 | 100.0% (8/8) | - | - | 0 |
| `thinkingmachines/inkling-2-small` | **12.00** | 0.0 | 26.7 | 12.5% (1/8) | 662 | $6.03 | 0 |
| `tencent/hy4-flash` | **10.57** | 0.0 | 23.5 | 12.5% (1/8) | 466 | $0.31 | 0 |
| `oracle/baseline` | **0.0** | 0.0 | 0.0 | 0.0% (0/8) | - | - | 0 |

## Per-Task Breakdown (8 Tasks)

| Task ID | Track | Lang | Wt | Ref Speedup / Score | `inkling-2-small` | `hy4-flash` |
| --- | --- | --- | ---: | --- | --- | --- |
| `hell-perf-01-succinct-pattern-engine` | perf | rust | 15% | 66.19x (**100.0**) | **0.0** (21t, $0.07) — 1.41x speedup (2-bit brute-force scan; no FM-Index/BWT compression) | **0.0** (47t, $0.03) — Failed EDIT exactness check |
| `hell-perf-02-dynamic-graph-router` | perf | cpp | 14% | 12.55x (**100.0**) | **0.0** (14t, $0.05) — 2.82x speedup (no Handler-Zang Lagrangian dual pruning) | **0.0** (43t, $0.02) — 1.09x speedup |
| `hell-perf-03-mvcc-wal-store` | perf | rust | 14% | 11.91x (**100.0**) | **0.0** (45t, $0.20) — 5.09x speedup (passed 7/7 ACID, lacked group-commit WAL batching) | **0.0** (20t, $0.02) — Failed hidden ACID/SSI evaluator (exit 1) |
| `hell-perf-04-sqlite-ledger-engine` | perf | typescript | 12% | 14.93x (**100.0**) | **0.0** (11t, $0.04) — 8.84x speedup (SQLite balances table only; no PRAGMA data_version delta cache) | **0.0** (43t, $0.02) — 9.07x speedup on 5-trial calibration (SQLite account_balances table only; below 11.5x gate) |
| `hell-real-01-raft-consensus` | real_world | rust | 12% | **100.0** | **100.0** (36t, $0.24) — PASS (clean hygiene, 100.0) | **88.1** (39t, $0.04) — PASS (-12 hygiene penalty -> 88.1) |
| `hell-real-02-ssa-optimizing-compiler` | real_world | typescript | 11% | **100.0** | **0.0** (82t, $0.63) — Failed 10/20 hidden compiler & regalloc tests | **0.0** (85t, $0.04) — Failed 8/20 hidden compiler & regalloc tests |
| `hell-real-03-compiler-typechecker` | real_world | typescript | 11% | **100.0** | **0.0** (70t, $0.68) — Runtime error on hidden 59-test GADT/Rank-2 suite | **0.0** (66t, $0.05) — Failed hidden 59-test GADT/Rank-2 suite |
| `hell-real-04-smt-dpllt-solver` | real_world | python | 11% | **100.0** | **0.0** (383t, $4.12) — 15/29 passed (unsound UNSAT cores that are actually SAT + 20s timeouts) | **0.0** (123t, $0.09) — 26/29 passed (unsound SAT on idl_job_shop_unsat + 2 UNKNOWN on unanchored Nelson-Oppen) |

## Empirical Calibration Notes (Retired Candidates)
- **18-file zero-spoiler static polyglot SEV-1 audit:** Retired because `hy4-flash` scored `100.0` (8/8) and `inkling-2-small` scored `93.3` (7/8). Fast non-frontier models already saturate static single-file bug detection.
- **Python ARIES crash-recovery repair (9 nested-crash suites):** Retired from Hell Mode because `inkling-2-small` passed all behavioral crash-recovery checks (8/9, only missing an 80-IO counter floor at 77 IOs), while `hy4-flash` passed 7/9 (failing WAL prefix truncation).
