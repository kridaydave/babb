# BABB 5-Model Cheap/Fast Arena Leaderboard

All 5 models evaluated on the same 11 CPU-graded BABB tasks (5-trial interleaved A/B perf on the same 4-core AMD EPYC VM; `perf-05-gpu-fused-kernel` skipped uniformly on CPU-only host with weights transparently renormalized).

## Overall Rankings

| Rank | Model | Overall | Perf (55%) | Real-World (45%) | Pass Rate | Tokens | LLM Cost |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| #1 | **Inkling 2 Small** (`thinkingmachines/inkling-2-small`) | **97.3** | 98.5 | 96.0 | 90.9% (10/11) | 2,638,737 | $0.29 |
| #2 | **Claude Haiku 5.5** (`anthropic/claude-haiku-5-5`) | **94.1** | 92.9 | 95.3 | 100.0% (11/11) | 5,207,206 | $0.16 |
| #3 | **Hy4 Flash** (`tencent/hy4-flash`) | **91.3** | 100.0 | 82.2 | 90.9% (10/11) | 16,402,640 | $0.18 |
| #4 | **Particle-1 (Free)** (`particle/particle-1`) | **90.2** | 80.8 | 100.0 | 90.9% (10/11) | 13,805,858 | $0.00 |
| #5 | **MiMo-V2.6 Flash** (`xiaomi/mimo-v2.6-flash`) | **89.4** | 100.0 | 78.3 | 81.8% (9/11) | 11,495,363 | $0.21 |

## 5-Axis Breakdown

| Axis | Inkling 2 Small | Claude Haiku 5.5 | Hy4 Flash | Particle-1 (Free) | MiMo-V2.6 Flash |
| --- | ---: | ---: | ---: | ---: | ---: |
| `systems_perf` | 98.0 | 90.7 | 100.0 | 75.0 | 100.0 |
| `fullstack_perf` | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 |
| `fullstack_shipping` | 88.8 | 94.4 | 100.0 | 100.0 | 89.1 |
| `systems_craft` | 100.0 | 94.8 | 65.2 | 100.0 | 65.2 |
| `engineering_judgment` | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 |

## Task-by-Task Matrix (Speedups = 5-Trial Interleaved A/B Median)

| Task ID | Lang | Wt | Inkling 2 Small | Claude Haiku 5.5 | Hy4 Flash | Particle-1 (Free) | MiMo-V2.6 Flash |
| --- | --- | ---: | --- | --- | --- | --- | --- |
| `perf-01-query-engine` | rust | 10% | **92.7x** (100) | **10.6x** (73) | **107.3x** (100) | **144.2x** (100) | **95.3x** (100) |
| `perf-02-lock-server` | go | 9% | **43.1x** (100) | **59.7x** (100) | **63.4x** (100) | FAIL (0) | **128.4x** (100) |
| `perf-03-log-pipeline` | cpp | 9% | **12.8x** (92) | **12.9x** (92) | **19.0x** (100) | **41.7x** (100) | **18.3x** (100) |
| `perf-04-dep-scheduler` | rust | 8% | **34.1x** (100) | **36.0x** (100) | **34.1x** (100) | **43.2x** (100) | **36.3x** (100) |
| `perf-06-api-tail-latency` | typescript | 11% | **28.9x** (100) | **29.6x** (100) | **45.2x** (100) | **25.3x** (100) | **59.3x** (100) |
| `real-01-fullstack-feature` | typescript | 9% | FAIL (80) | PASS (90) (-10) | PASS (100) | PASS (100) | PASS (100) |
| `real-02-sdk-migration` | typescript | 7% | PASS (100) | PASS (100) | PASS (100) | PASS (100) | FAIL (75) |
| `real-03-legacy-refactor` | go | 8% | PASS (100) | PASS (85) (-15) | PASS (100) | PASS (100) | PASS (100) (-0) |
| `real-04-race-heisenbug` | go | 8% | PASS (100) | PASS (100) | FAIL (0) | PASS (100) | FAIL (0) |
| `real-05-protocol-spec` | rust | 7% | PASS (100) | PASS (100) | PASS (100) | PASS (100) | PASS (100) |
| `real-06-pr-bug-audit` | multi-lang | 6% | PASS (100) | PASS (100) | PASS (100) | PASS (100) | PASS (100) |
