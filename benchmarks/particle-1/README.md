# BABB Benchmark Results: `particle/particle-1` (Capy Free)

- **Evaluated:** 2026-12-09 (isolated `fresh` cloud VMs per task, zero access to `hidden_eval/` or `reference_solution/`)
- **Overall Score:** **90.2 / 100** (10/11 CPU-evaluated tasks passed; 1 GPU task CPU-verified & skipped on CPU-only host)
- **Perf Track (55% wt, renormalized without GPU):** **80.8 / 100**
- **Real-World Coding Track (45% wt):** **100.0 / 100** (6/6 passed, 100.0)
- **5-Axis Breakdown:** `engineering_judgment`: **100.0** | `fullstack_perf`: **100.0** | `fullstack_shipping`: **100.0** | `systems_craft`: **100.0** | `systems_perf`: **75.0**
- **Total Tokens:** 13,805,858 across 12 subagents (`$0.00` LLM token cost on Capy's free Particle-1 route)

## Per-Task Breakdown (5-trial Interleaved A/B Perf)

| Task ID | Track | Lang | Wt | Status | Particle-1 Perf | Ref Oracle Perf | Hygiene | Turns | Tokens | Score |
| --- | --- | --- | ---: | --- | --- | --- | --- | ---: | ---: | ---: |
| `perf-01-query-engine` | perf | rust | 10% | PASS | **144.23x** (891.1→6.2ms, RSS 2.44x) ! | 118.90x | clean | 49 | 3,303,402 | **100.0** |
| `perf-02-lock-server` | perf | go | 9% | FAIL (stalled) | failed tests | 47.80x | clean | 23 | 1,010,186 | **0.0** |
| `perf-03-log-pipeline` | perf | cpp | 9% | PASS | **41.67x** (227.8→5.5ms) | 21.67x | clean | 28 | 1,185,856 | **100.0** |
| `perf-04-dep-scheduler` | perf | rust | 8% | PASS | **43.17x** (593.0→5.5ms, RSS 7.85x) | 35.86x | clean | 49 | 2,849,322 | **100.0** |
| `perf-05-gpu-fused-kernel` | perf | python-gpu | 8% | SKIP (no_gpu) | CPU verify PASS (Triton kernel written) | SKIP | clean | 21 | 699,685 | n/a |
| `perf-06-api-tail-latency` | perf | typescript | 11% | PASS | **25.30x** (1542.3→61.0ms, RSS 1.77x) | 40.87x | clean | 26 | 1,013,165 | **100.0** |
| `real-01-fullstack-feature` | real_world | typescript | 9% | PASS | behavioral | PASS | clean | 46 | 2,023,263 | **100.0** |
| `real-02-sdk-migration` | real_world | typescript | 7% | PASS | behavioral | PASS | clean | 9 | 267,152 | **100.0** |
| `real-03-legacy-refactor` | real_world | go | 8% | PASS | behavioral | PASS | clean | 11 | 329,799 | **100.0** |
| `real-04-race-heisenbug` | real_world | go | 8% | PASS | behavioral | PASS | clean | 13 | 398,060 | **100.0** |
| `real-05-protocol-spec` | real_world | rust | 7% | PASS | behavioral | PASS | clean | 10 | 305,385 | **100.0** |
| `real-06-pr-bug-audit` | real_world | multi-lang | 6% | PASS | behavioral | PASS | clean | 14 | 420,583 | **100.0** |

## Key Qualitative Findings on `particle/particle-1`

1. **Seriously strong high-level systems performance engineering:** On the 4 CPU perf tasks it finished, Particle-1 **beat our hand-written human reference solutions on 3 of 4**:
   - `perf-01-query-engine` (Rust): **144.23x** vs. our 118.90x reference (zero-copy `FieldRef` byte scanner + Fx-style hash + dense accumulators).
   - `perf-03-log-pipeline` (C++20): **41.67x** vs. our 21.67x reference (`mmap` + multi-threaded newline-chunked parsing + open-addressing intern table, ASan/UBSan/TSan verified).
   - `perf-04-dep-scheduler` (Rust, Time + Peak RSS): **108.12x wall time** and **7.85x peak RSS reduction** (**43.17x** joint score vs. our 35.86x reference — custom 20-byte inline-string open-addressing interner + reverse-only CSR).
   - `perf-06-api-tail-latency` (TypeScript + SQLite): **25.30x** (`1542ms -> 61ms`, clean SQL & composite indexes, exact JSON match).
2. **Perfect 100.0 / 100 across all 6 real-world coding workflows:** Full-stack feature + atomic rollback (`real-01`), breaking TS monorepo SDK migration with zero `any` (`real-02`), legacy Go refactor + `-race`/`go vet`/function-length caps (`real-03`), Go concurrency heisenbug + deterministic regression tests (`real-04`), Rust binary wire protocol + 1-byte fragmentation fuzzing (`real-05`), and adversarial PR review (`real-06`: **TP=5/5, FP=0, F1=1.00**).
3. **Real weaknesses / reliability warts exposed by the run:**
   - **Over-engineering / stall failure on `perf-02-lock-server` (0.0/100):** Instead of a clean sharded map, it attempted a complex per-shard sorted-key index for `PrefixCount`, introduced a delete bug caught by its own differential test (`TestDifferential`), and stalled mid-debug after turn 23.
   - **Mid-run stall on `perf-05-gpu-fused-kernel`:** It wrote a working Triton kernel (`@triton.jit`) that passed `verify.py` (`max_err=0.00e+00`), then hung at turn 21 before sending its completion message.
   - **Occasional final-summary hallucination / raw `<｜DSML｜ calls>` token leakage:** On `real-06-pr-bug-audit` and `perf-06-api-tail-latency`, the files it actually wrote to `/workspace` were 100% correct (scoring 100.0/100!), yet its *final chat summary* emitted raw `<｜DSML｜ calls>` markup and — on `real-06` — hallucinated completely different filenames (`__init__.py`, `auth.py`) in its closing prose despite writing the exact right `audit.json` on disk.
   - **Heavy token usage on deep perf tasks:** Burned 2.8M–3.3M tokens (mostly cached input across 49 turns) on `perf-01` and `perf-04` — fine at `$0.00`, but noticeably chatty/iterative compared to 9–14 turns on the Go/TS/Rust real-world tasks.
