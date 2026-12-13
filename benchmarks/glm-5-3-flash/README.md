# GLM 5.3 Flash on BABB v2.2 (Hell Mode)

`zai/glm-5.3-flash`, run as a Capy subagent per task (`capy-subagent-fresh-medium`), 0 transcript peeks, answer keys (`hidden_eval`, `reference_solution`) deleted from each worker's checkout before implementation. Scores are the median of three full evaluation passes.

| Metric | Value |
| --- | ---: |
| Overall | **16.19** |
| Perf track (55%) | 9.44 |
| Real-World track (45%) | 24.44 |
| Pass rate | 12.5% (1/8) |
| Total turns | 1,419 |
| Total tokens | 280,911,498 |
| LLM cost | $9.56 |

## Per-task results

| Task | Track | Score | Speedup / detail |
| --- | --- | ---: | --- |
| `hell-perf-01-succinct-pattern-engine` | perf | 0.00 | 9.17x; correct, but below the 25x FM-Index gate; 904 added lines (-12.2 hygiene) |
| `hell-perf-02-dynamic-graph-router` | perf | 0.00 | 1.77x; stopped at 150 turns, far below the 7x gate |
| `hell-perf-03-mvcc-wal-store` | perf | 22.09 | 7.05x; passed ACID + Cahill SSI |
| `hell-perf-04-sqlite-ledger-engine` | perf | 17.51 | 12.29x; sits just above the 11.5x gate |
| `hell-real-01-raft-consensus` | real_world | 0.00 | 6/7 hidden tests; `t03_joint_consensus_dual_quorum_safety` fails |
| `hell-real-02-ssa-optimizing-compiler` | real_world | 0.00 | 17/20 hidden tests (SCCP dead-branch, DCE, zero-spill fail) |
| `hell-real-03-compiler-typechecker` | real_world | 0.00 | 49/59 hidden tests; 1872 added lines (-15 hygiene) |
| `hell-real-04-smt-dpllt-solver` | real_world | 100.00 | 29/29; clean pass |

## What it shows

GLM 5.3 Flash is the second cheap model to clear a Hell Mode task outright, and the only one besides DeepSeek V4.1 Flash 1017 to pass the DPLL(T) SMT solver. Its ceiling is still the same wall: unguided architectural work on succinct indexes, NP-hard routing, joint consensus and compiler backends fails or lands under the perf gates. It is also the most token-hungry model tested so far, 281M tokens and $9.56 for one suite.

Reproduce with `PYTHONPATH=. python3 -m babb.cli report benchmarks/*/*.json` or the saved scorecard in `glm-5.3-flash-scorecard.html`.
