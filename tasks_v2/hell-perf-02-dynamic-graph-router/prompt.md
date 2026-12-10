# Task: Optimize a Dynamic Resource-Constrained Graph Router (C++20)

You are given an already-compiled `-O3` C++20 directed graph routing engine (`router.hpp`, `router.cpp`, `main.cpp`) handling dynamic edge mutations and exact Resource-Constrained Shortest Path (`RCSP`) queries.

## Graph & Operations Specification
- Directed multigraph with `N` vertices (`0..N-1`) and `M` directed edges (`0..M-1`).
- Each edge `e` has `(u, v, time_w >= 1, toll_w >= 0, tag_mask: uint16_t, active: bool = true)`.
- Operations stream:
  1. `RCSP src dst max_toll forbidden_mask` — Find the **exact minimum total `time_w`** of a directed path from `src` to `dst` using ONLY edges with `active == true` and `(edge.tag_mask & forbidden_mask) == 0` such that the path's **total `toll_w <= max_toll`**. Print `-1` if no feasible path exists (and `0` if `src == dst`).
  2. `UPD edge_id new_time new_toll` — Permanently updates edge `edge_id`'s `time_w` and `toll_w` (produces no output).
  3. `TOGGLE edge_id active_flag` — Sets edge `edge_id`'s `active` status to `0` (disabled) or `1` (enabled) (produces no output).

## Constraints & Grading
- **C++20 standard library only** (`g++ -O3 -std=c++20 -Wall -Wextra`). Keep `Makefile` and `router.hpp` API intact with zero compiler warnings.
- **Strict all-or-nothing correctness:** Every single `RCSP` query output MUST be 100% exact across cycles, parallel edges, zero-toll edges, tight budgets, infeasible budgets, and interleaved `UPD`/`TOGGLE` mutations. One suboptimal or wrong answer = 0.0.
- **Performance:** Evaluated via interleaved A/B trials against the baseline (which is already a clean `-O3` Pareto-dominated label-setting RCSP solver). Speedups below the floor score 0.0.
