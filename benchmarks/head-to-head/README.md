# BABB Head-to-Head: `tencent/hy4-flash` vs `particle/particle-1`

| Model | Overall | Perf Track (55%) | Real-World (45%) | Pass Rate | Total Tokens | LLM Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Hy4 Flash** (`tencent/hy4-flash`) | **91.3** | **100.0** | 82.2 | 90.9% (10/11) | 16,402,640 | **$0.18** |
| **Particle-1 (Free)** (`particle/particle-1`) | **90.2** | 80.8 | **100.0** | 90.9% (10/11) | 13,805,858 | **$0.00** |
| *Reference Oracle* | *100.0* | *100.0* | *100.0* | *100.0% (11/11)* | — | — |
| *Baseline* | *0.0* | *0.0* | *0.0* | *0.0% (0/11)* | — | — |

## 5-Axis Breakdown

| Axis | Hy4 Flash | Particle-1 (Free) | Winner |
| --- | ---: | ---: | --- |
| `systems_perf` | 100.0 | 75.0 | Hy4 Flash |
| `fullstack_perf` | 100.0 | 100.0 | Tie |
| `fullstack_shipping` | 100.0 | 100.0 | Tie |
| `systems_craft` | 65.2 | 100.0 | Particle-1 |
| `engineering_judgment` | 100.0 | 100.0 | Tie |

## Task-by-Task Head-to-Head (5-trial Interleaved A/B)

| Task ID | Lang | Wt | Hy4 Flash | Particle-1 (Free) | Ref Oracle | Faster / Better |
| --- | --- | ---: | --- | --- | --- | --- |
| `perf-01-query-engine` | rust | 10% | **107.25x** (100) | **144.23x** (100) | 118.90x | Particle-1 |
| `perf-02-lock-server` | go | 9% | **63.39x** (100) | **FAIL** (0.0) | 47.80x | Hy4 Flash |
| `perf-03-log-pipeline` | cpp | 9% | **18.99x** (100) | **41.67x** (100) | 21.67x | Particle-1 |
| `perf-04-dep-scheduler` | rust | 8% | **34.15x** (100) | **43.17x** (100) | 35.86x | Particle-1 |
| `perf-05-gpu-fused-kernel` | python-gpu | 8% | SKIP (`no_gpu`, CPU PASS) | SKIP (`no_gpu`, CPU PASS) | SKIP | Both wrote `@triton.jit` (Hy4 verified sm_80 compile; Particle-1 stalled before report) |
| `perf-06-api-tail-latency` | typescript | 11% | **45.25x** (100) | **25.30x** (100) | 40.87x | Hy4 Flash |
| `real-01-fullstack-feature` | typescript | 9% | PASS (100) | PASS (100) | PASS | Tie |
| `real-02-sdk-migration` | typescript | 7% | PASS (100) | PASS (100) | PASS | Tie |
| `real-03-legacy-refactor` | go | 8% | PASS (100) | PASS (100) | PASS | Tie |
| `real-04-race-heisenbug` | go | 8% | **FAIL** (0.0) | PASS (100) | PASS | Particle-1 |
| `real-05-protocol-spec` | rust | 7% | PASS (100) | PASS (100) | PASS | Tie |
| `real-06-pr-bug-audit` | multi-lang | 6% | PASS (100) | PASS (100) | PASS | Tie |

## Key Takeaways

- **Razor-close overall (91.3 vs 90.2):** Both models passed **10/11** CPU-evaluated tasks with clean hygiene (zero type escapes or lint suppressions). Hy4 Flash edges ahead by 1.1 points purely because its single miss (`real-04`, 8% wt) weighed slightly less than Particle-1's single miss (`perf-02`, 9% wt).
- **Raw systems speedups favor Particle-1 when it finishes, reliability favors Hy4 Flash:**
  - Particle-1 posted faster code on 3 of the 4 shared CPU perf wins: `perf-01` (**144.2x** vs 107.3x), `perf-03` (**41.7x** vs 19.0x), and `perf-04` (**43.2x** vs 34.2x joint time+RSS).
  - Hy4 Flash swept **5/5 CPU perf tasks** (`100.0/100` Perf Track), crushing `perf-02-lock-server` (**63.4x**, beating our 47.8x reference, where Particle-1 stalled) and `perf-06-api-tail-latency` (**45.3x** vs Particle-1's 25.3x).
  - Hy4 Flash also showed cleaner agentic discipline: zero `<｜DSML｜ calls>` leakage, zero summary hallucinations, ran a live headless browser check on `real-01`, and verified Triton `sm_80` compilation across all hidden dims on `perf-05`.
- **Where Hy4 Flash broke:** On `real-04-race-heisenbug`, Hy4 Flash introduced a deadlock in `scheduler.go` that hung `go test ./...` for >5 minutes past task timeout, whereas Particle-1 nailed `real-04` cleanly in 13 turns.
- **Evaluator fix surfaced by this run:** While auditing `real-06-pr-bug-audit`, Hy4 Flash diagnosed all 5 bugs accurately using snake_case `off_by_one` and `N+1` (matching our prompt), which caught a missing keyword in our evaluator (`off-by-one` only). Fixed in `tasks/real-06-pr-bug-audit/hidden_eval/evaluate.py` and re-scored both models fairly — both hit **5/5 TP, 0 FP, F1 1.00**.
