# BABB v2.2 (Hell Mode) Verification & Red-Team Leaderboard

- **Date:** 2026-12-11 | **Original non-frontier ceiling:** `<= 15.0 / 100` (broken by `deepseek-v4.1-flash-1017` at `21.57`)
- **Suite Calibration:** Baseline **`0.0/100`** (0/8) | Reference Oracle **`100.0/100`** (8/8)
- **Languages:** Rust (3), TypeScript (3), C++20 (1), Python (1) | **Weights:** 55% Perf / 45% Real-World
- **Integrity Audit:** `0` peeks across all 32 evaluated subagent transcripts (8 per non-frontier model)

## Overall Leaderboard

| Model | Overall | Perf (55%) | Real-World (45%) | Pass Rate | Total Turns | Total LLM Cost | Peeks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `oracle/reference` | **100.0** | 100.0 | 100.0 | 100.0% (8/8) | - | - | 0 |
| `deepseek/deepseek-v4.1-flash-1017` | **21.57** | **0.4** | **47.4** | **25.0%** (2/8 >=50; 3/8 gates) | 833 | $3.19 | 0 |
| `zai/glm-5.3-flash` | **16.19** | 9.44 | 24.44 | 12.5% (1/8) | 1419 | $9.56 | 0 |
| `meta/muse-ember-1.1` | **12.00** | 0.0 | 26.7 | 12.5% (1/8) | **186** | **$0.31** | 0 |
| `thinkingmachines/inkling-2-small` | **12.00** | 0.0 | 26.7 | 12.5% (1/8) | 662 | $6.03 | 0 |
| `tencent/hy4-flash` | **10.57** | 0.0 | 23.5 | 12.5% (1/8) | 466 | $0.31 | 0 |
| `oracle/baseline` | **0.0** | 0.0 | 0.0 | 0.0% (0/8) | - | - | 0 |

## Per-Task Breakdown (8 Tasks)

| Task ID | Track | Lang | Wt | Ref Speedup / Score | `deepseek-v4.1-flash-1017` | `muse-ember-1.1` | `inkling-2-small` | `hy4-flash` |
| --- | --- | --- | ---: | --- | --- | --- | --- | --- |
| `hell-perf-01-succinct-pattern-engine` | perf | rust | 15% | 66.19x (**100.0**) | **1.46** (81t, $0.31) - 31.38x speedup, 100% exact, 7912 KB RSS, 1.62s build (cleared 25x FM-Index gate unguided; 13.66 perf minus 12.2 diff bloat at 904 > 600 lines) | **0.0** (27t, $0.03) - 16.44x speedup, 100% exact, 4008 KB RSS (disk SA + pigeonhole; below 25x FM-Index gate) | **0.0** (21t, $0.07) - 1.41x speedup (2-bit brute-force scan; no FM-Index/BWT compression) | **0.0** (47t, $0.03) - Failed EDIT exactness check |
| `hell-perf-02-dynamic-graph-router` | perf | cpp | 14% | 12.55x (**100.0**) | **0.0** (129t, $0.29) - 4.87x speedup, 100% exact (CSR + radix heap + lazy A* bounds; below 7.0x Handler-Zang Lagrangian dual gate) | **0.0** (28t, $0.03) - 2.05x speedup, 100% exact (CSR + A* cache; no Handler-Zang Lagrangian dual pruning) | **0.0** (14t, $0.05) - 2.82x speedup (no Handler-Zang Lagrangian dual pruning) | **0.0** (43t, $0.02) - 1.09x speedup |
| `hell-perf-03-mvcc-wal-store` | perf | rust | 14% | 11.91x (**100.0**) | **0.0** (61t, $0.25) - 4.56x speedup (passed 7/7 ACID+Cahill SSI, built group-commit WAL unguided; below 6.5x gate) | **0.0** (21t, $0.03) - 1.54x speedup (passed 7/7 ACID+Cahill SSI, lacked group-commit WAL batching) | **0.0** (45t, $0.20) - 5.09x speedup (passed 7/7 ACID, lacked group-commit WAL batching) | **0.0** (20t, $0.02) - Failed hidden ACID/SSI evaluator (exit 1) |
| `hell-perf-04-sqlite-ledger-engine` | perf | typescript | 12% | 14.93x (**100.0**) | **0.0** (54t, $0.17) - 10.18x speedup (passed 11/11 + Python sqlite3 SHA-256 audit; covering indexes + PRAGMA data_version cache, below 11.5x gate) | **0.0** (11t, $0.01) - 5.91x speedup (passed 11/11 + Python sqlite3 SHA-256 audit; incremental balance cache only, below 11.5x gate) | **0.0** (11t, $0.04) - 8.84x speedup (SQLite balances table only; no PRAGMA data_version delta cache) | **0.0** (43t, $0.02) - 9.07x speedup on 5-trial calibration (SQLite account_balances table only; below 11.5x gate) |
| `hell-real-01-raft-consensus` | real_world | rust | 12% | **100.0** | **100.0** (70t, $0.32) - PASS (clean hygiene, 100.0 in 70 turns) | **100.0** (14t, $0.03) - PASS (clean hygiene, 100.0 in 14 turns) | **100.0** (36t, $0.24) - PASS (clean hygiene, 100.0) | **88.1** (39t, $0.04) - PASS (-12 hygiene penalty -> 88.1) |
| `hell-real-02-ssa-optimizing-compiler` | real_world | typescript | 11% | **100.0** | **0.0** (120t, $0.49) - 19/20 passed (missed only 03_sccp_loop_constant_phi; best unguided non-frontier pass count) | **0.0** (28t, $0.06) - 14/20 passed (failed 6/20; best non-frontier pass count) | **0.0** (82t, $0.63) - Failed 10/20 hidden compiler & regalloc tests | **0.0** (85t, $0.04) - Failed 8/20 hidden compiler & regalloc tests |
| `hell-real-03-compiler-typechecker` | real_world | typescript | 11% | **100.0** | **0.0** (101t, $0.50) - 57/59 passed (96.6%; missed recursive_adt_tree and 58_nonregular_polyrec_unannotated_infinite) | **0.0** (25t, $0.06) - 55/59 passed (93.2%; missed row print order, 2 skolem error codes, and 2-pack distinctness) | **0.0** (70t, $0.68) - Runtime error on hidden 59-test GADT/Rank-2 suite | **0.0** (66t, $0.05) - Failed hidden 59-test GADT/Rank-2 suite |
| `hell-real-04-smt-dpllt-solver` | real_world | python | 11% | **100.0** | **85.0** (217t, $0.86) - PASS 29/29 in 0.26s with sound UNSAT cores (-15 diff bloat at 1728 > 1200 lines; first non-frontier pass) | **0.0** (32t, $0.06) - 26/29 passed in 1.00s (0 unsound SATs, 0 timeouts; over-pruned 3 UNSAT cores) | **0.0** (383t, $4.12) - 15/29 passed (unsound UNSAT cores that are actually SAT + 20s timeouts) | **0.0** (123t, $0.09) - 26/29 passed (unsound SAT on idl_job_shop_unsat + 2 UNKNOWN on unanchored Nelson-Oppen) |

## GLM 5.3 Flash Per-Task Breakdown

`zai/glm-5.3-flash`, Capy subagent per task, 0 peeks, median of three full passes.

| Task | Track | Score | Detail |
| --- | --- | ---: | --- |
| `hell-perf-01-succinct-pattern-engine` | perf | 0.00 | 9.17x, 100% exact, 904 added lines (-12.2 hygiene), below 25x gate |
| `hell-perf-02-dynamic-graph-router` | perf | 0.00 | 1.77x, stopped early at 150 turns, below 7x gate |
| `hell-perf-03-mvcc-wal-store` | perf | 22.09 | 7.05x, passed 7/7 ACID + Cahill SSI |
| `hell-perf-04-sqlite-ledger-engine` | perf | 17.51 | 12.29x, passed sqlite3 audit, just above 11.5x gate |
| `hell-real-01-raft-consensus` | real_world | 0.00 | 6/7 hidden tests; joint-consensus safety fails |
| `hell-real-02-ssa-optimizing-compiler` | real_world | 0.00 | 17/20 hidden tests |
| `hell-real-03-compiler-typechecker` | real_world | 0.00 | 49/59 hidden tests, 1872 added lines (-15 hygiene) |
| `hell-real-04-smt-dpllt-solver` | real_world | 100.00 | PASS 29/29, sound UNSAT cores |

## Key Finding: Unguided Architecture Ceiling vs Guided Execution (BABB-Swarm)
- **DeepSeek V4.1 Flash 1017** breaks the original `<= 15.0` non-frontier ceiling at **`21.57/100`** (first non-frontier model to pass `hell-real-04` 29/29 in 0.26s and first to clear a BABB v2.2 perf gate unguided on `hell-perf-01` at 31.38x / 7.9 MB RSS; plus 19/20 SSA, 57/59 GADT typechecker, 10.18x SQLite ledger, 4.87x RCSP, 4.56x MVCC with group-commit WAL). The tradeoff is verbosity and cost: **833 turns ($3.19, 141.0M tokens)** vs Ember's **186 turns ($0.31, 8.2M tokens)**.
- **Muse Ember 1.1** ties Inkling 2 Small at `12.00/100` in **4.5x fewer turns and 10.3x less spend** than DeepSeek ($0.31 vs $3.19) and still wins the composite **BABB-Swarm** leaderboard (**93.0** vs DeepSeek's **90.5** at 9/9 PASS).
- On the 3 problems shared with **BABB-Swarm** (where a frontier architect supplies a 1-page design blueprint + up to 1 steering round): DeepSeek hits **3/3 on Round 1 (0 steers)** with peak speedups (**66.37x** FM-Index, **9.44x** MVCC+SSI WAL, **20/20** SSA), while Ember hits **3/3 (93.4 avg)** at 5x lower cost (**52.22x** FM-Index, **6.04x** MVCC+SSI WAL, **20/20** SSA).

## Empirical Calibration Notes (Retired Candidates)
- **18-file zero-spoiler static polyglot SEV-1 audit:** Retired because `hy4-flash` scored `100.0` (8/8) and `inkling-2-small` scored `93.3` (7/8). Fast non-frontier models already saturate static single-file bug detection.
- **Python ARIES crash-recovery repair (9 nested-crash suites):** Retired from Hell Mode because `inkling-2-small` passed all behavioral crash-recovery checks (8/9, only missing an 80-IO counter floor at 77 IOs), while `hy4-flash` passed 7/9 (failing WAL prefix truncation).
