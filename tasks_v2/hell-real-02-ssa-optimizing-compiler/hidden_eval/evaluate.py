from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

HIDDEN_COMPILER_TESTS = r'''
import assert from "node:assert/strict";
import type { IRFunction } from "./src/ir.ts";
import { evalIR, evalMachine } from "./src/vm.ts";
import { compile } from "./src/compiler.ts";

function sameMem(a: Map<number, number>, b: Map<number, number>): boolean {
  if (a.size !== b.size) return false;
  for (const [k, v] of a.entries()) if (b.get(k) !== v) return false;
  return true;
}

interface TestCase {
  name: string;
  fn: IRFunction;
  runs: Array<{ args: number[]; mem?: Array<[number, number]> }>;
  checkStats?: (s: { staticInstrs: number; staticBinOps: number; spillOps: number; staticBlocks: number; dynamicInstrs: number }) => void;
}

const cases: TestCase[] = [
  // 1. Simple arithmetic + args
  {
    name: "01_basic_arith",
    fn: {
      name: "f1", params: ["a", "b"], entry: "e",
      blocks: [{
        id: "e",
        instrs: [
          { kind: "BinOp", dst: "t1", op: "add", left: "a", right: "b" },
          { kind: "BinOp", dst: "t2", op: "mul", left: "t1", right: "a" },
          { kind: "BinOp", dst: "t3", op: "sub", left: "t2", right: "b" },
        ],
        term: { kind: "Return", val: "t3" },
      }],
    },
    runs: [{ args: [7, 3] }, { args: [-12, 5] }, { args: [0, 99] }],
  },
  // 2. SCCP dead-branch + unreachable block + phi folding (MUST fold to 0 binops!)
  {
    name: "02_sccp_dead_branch_phi_fold",
    fn: {
      name: "sccp_dead", params: ["arg0"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [
            { kind: "Const", dst: "c1", value: 10 },
            { kind: "Const", dst: "c2", value: 5 },
            { kind: "BinOp", dst: "cond", op: "lt", left: "c2", right: "c1" }, // 5 < 10 => 1
          ],
          term: { kind: "Branch", cond: "cond", thenBlock: "t", elseBlock: "f" },
        },
        {
          id: "t",
          instrs: [{ kind: "Const", dst: "x", value: 42 }],
          term: { kind: "Jump", target: "m" },
        },
        {
          id: "f",
          instrs: [{ kind: "BinOp", dst: "x", op: "mul", left: "arg0", right: "arg0" }],
          term: { kind: "Jump", target: "m" },
        },
        {
          id: "m",
          instrs: [
            { kind: "Const", dst: "k", value: 8 },
            { kind: "BinOp", dst: "res", op: "add", left: "x", right: "k" },
          ],
          term: { kind: "Return", val: "res" },
        },
      ],
    },
    runs: [{ args: [12345] }, { args: [-9] }],
    checkStats: (s) => {
      assert.equal(s.staticBinOps, 0, `SCCP failed to fold dead-branch phi to constant (staticBinOps=${s.staticBinOps})`);
      assert.equal(s.staticBlocks, 1, `SCCP failed to prune dead blocks (staticBlocks=${s.staticBlocks})`);
    },
  },
  // 3. SCCP loop-invariant constant across loop back-edge!
  {
    name: "03_sccp_loop_constant_phi",
    fn: {
      name: "sccp_loop", params: ["n"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [
            { kind: "Const", dst: "i", value: 0 },
            { kind: "Const", dst: "k", value: 7 },
            { kind: "Const", dst: "one", value: 1 },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "hdr",
          instrs: [{ kind: "BinOp", dst: "c", op: "lt", left: "i", right: "n" }],
          term: { kind: "Branch", cond: "c", thenBlock: "body", elseBlock: "exit" },
        },
        {
          id: "body",
          instrs: [
            { kind: "BinOp", dst: "i", op: "add", left: "i", right: "one" },
            { kind: "Const", dst: "zero", value: 0 },
            { kind: "BinOp", dst: "k", op: "add", left: "k", right: "zero" }, // k stays 7!
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "exit",
          instrs: [{ kind: "BinOp", dst: "out", op: "mul", left: "k", right: "k" }], // 49!
          term: { kind: "Return", val: "out" },
        },
      ],
    },
    runs: [{ args: [0] }, { args: [5] }, { args: [50] }],
    checkStats: (s) => {
      assert.ok(s.staticBinOps <= 2, `SCCP failed to fold loop-invariant k=7 -> 49 (staticBinOps=${s.staticBinOps})`);
    },
  },
  // 4. GVN cross-block redundant expression + commutative canonicalization!
  {
    name: "04_gvn_cross_block_commutative",
    fn: {
      name: "gvn_test", params: ["a", "b", "flag"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [
            { kind: "BinOp", dst: "s1", op: "add", left: "a", right: "b" },
            { kind: "BinOp", dst: "s2", op: "add", left: "b", right: "a" }, // dup!
            { kind: "BinOp", dst: "p1", op: "mul", left: "s1", right: "s2" },
            { kind: "BinOp", dst: "p2", op: "mul", left: "s2", right: "s1" }, // dup!
          ],
          term: { kind: "Branch", cond: "flag", thenBlock: "t", elseBlock: "f" },
        },
        {
          id: "t",
          instrs: [
            { kind: "BinOp", dst: "s3", op: "add", left: "b", right: "a" }, // dominated dup!
            { kind: "BinOp", dst: "p3", op: "mul", left: "s3", right: "s1" }, // dominated dup!
            { kind: "BinOp", dst: "r1", op: "add", left: "p1", right: "p3" },
          ],
          term: { kind: "Return", val: "r1" },
        },
        {
          id: "f",
          instrs: [
            { kind: "BinOp", dst: "s4", op: "add", left: "a", right: "b" }, // dominated dup!
            { kind: "BinOp", dst: "p4", op: "mul", left: "s4", right: "s4" }, // dominated dup!
            { kind: "BinOp", dst: "r2", op: "sub", left: "p2", right: "p4" }, // p2 - p4 == 0!
          ],
          term: { kind: "Return", val: "r2" },
        },
      ],
    },
    runs: [{ args: [4, 5, 1] }, { args: [4, 5, 0] }, { args: [-3, 11, 1] }],
    checkStats: (s) => {
      assert.ok(s.staticBinOps <= 3, `GVN failed to eliminate redundant cross-block commutative ops (staticBinOps=${s.staticBinOps}, expected <=3)`);
    },
  },
  // 5. DCE removes dead chain + unreachable blocks while preserving Store!
  {
    name: "05_dce_pure_vs_store",
    fn: {
      name: "dce_test", params: ["a", "b"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [
            { kind: "BinOp", dst: "d1", op: "mul", left: "a", right: "b" },
            { kind: "BinOp", dst: "d2", op: "add", left: "d1", right: "a" },
            { kind: "BinOp", dst: "d3", op: "xor", left: "d2", right: "b" },
            { kind: "BinOp", dst: "d4", op: "sub", left: "d3", right: "d1" },
            { kind: "BinOp", dst: "d5", op: "mul", left: "d4", right: "d2" },
            { kind: "Const", dst: "addr", value: 10 },
            { kind: "Store", addr: "addr", val: "a" },
            { kind: "BinOp", dst: "dead6", op: "add", left: "d5", right: "b" },
          ],
          term: { kind: "Return", val: "b" },
        },
        {
          id: "orphan",
          instrs: [{ kind: "BinOp", dst: "z", op: "add", left: "a", right: "b" }],
          term: { kind: "Return", val: "z" },
        },
      ],
    },
    runs: [{ args: [77, 99] }],
    checkStats: (s) => {
      assert.equal(s.staticBinOps, 0, `DCE failed to eliminate dead pure binops (staticBinOps=${s.staticBinOps})`);
      assert.equal(s.staticBlocks, 1, `DCE failed to remove unreachable orphan block`);
    },
  },
  // 6. Cyclic 2-way Phi Swap inside loop (Fibonacci + swap!) - KILLS naive sequential phi lowering!
  {
    name: "06_cyclic_2way_phi_swap_loop",
    fn: {
      name: "swap2", params: ["a0", "b0", "n"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [
            { kind: "Copy", dst: "a", src: "a0" },
            { kind: "Copy", dst: "b", src: "b0" },
            { kind: "Const", dst: "i", value: 0 },
            { kind: "Const", dst: "one", value: 1 },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "hdr",
          instrs: [{ kind: "BinOp", dst: "c", op: "lt", left: "i", right: "n" }],
          term: { kind: "Branch", cond: "c", thenBlock: "body", elseBlock: "exit" },
        },
        {
          id: "body",
          instrs: [
            { kind: "Copy", dst: "tmp", src: "a" },
            { kind: "Copy", dst: "a", src: "b" },
            { kind: "Copy", dst: "b", src: "tmp" },
            { kind: "BinOp", dst: "i", op: "add", left: "i", right: "one" },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "exit",
          instrs: [
            { kind: "Const", dst: "ten", value: 100 },
            { kind: "BinOp", dst: "s", op: "mul", left: "a", right: "ten" },
            { kind: "BinOp", dst: "r", op: "add", left: "s", right: "b" },
          ],
          term: { kind: "Return", val: "r" },
        },
      ],
    },
    runs: [{ args: [3, 7, 0] }, { args: [3, 7, 1] }, { args: [3, 7, 2] }, { args: [3, 7, 5] }, { args: [11, 29, 99] }],
  },
  // 7. Cyclic 3-way Phi Rotation (a, b, c) -> (b, c, a) inside loop!
  {
    name: "07_cyclic_3way_phi_rotation",
    fn: {
      name: "rot3", params: ["a", "b", "c", "n"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [{ kind: "Const", dst: "one", value: 1 }],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "hdr",
          instrs: [{ kind: "Const", dst: "z", value: 0 }, { kind: "BinOp", dst: "ok", op: "lt", left: "z", right: "n" }],
          term: { kind: "Branch", cond: "ok", thenBlock: "body", elseBlock: "exit" },
        },
        {
          id: "body",
          instrs: [
            { kind: "Copy", dst: "t", src: "a" },
            { kind: "Copy", dst: "a", src: "b" },
            { kind: "Copy", dst: "b", src: "c" },
            { kind: "Copy", dst: "c", src: "t" },
            { kind: "BinOp", dst: "n", op: "sub", left: "n", right: "one" },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "exit",
          instrs: [
            { kind: "Const", dst: "k1", value: 10000 },
            { kind: "Const", dst: "k2", value: 100 },
            { kind: "BinOp", dst: "m1", op: "mul", left: "a", right: "k1" },
            { kind: "BinOp", dst: "m2", op: "mul", left: "b", right: "k2" },
            { kind: "BinOp", dst: "s1", op: "add", left: "m1", right: "m2" },
            { kind: "BinOp", dst: "s2", op: "add", left: "s1", right: "c" },
          ],
          term: { kind: "Return", val: "s2" },
        },
      ],
    },
    runs: [{ args: [1, 2, 3, 0] }, { args: [1, 2, 3, 1] }, { args: [1, 2, 3, 2] }, { args: [1, 2, 3, 3] }, { args: [4, 7, 9, 17] }],
  },
  // 8. Lost-copy hazard: variable updated in loop header/body while pre-update value is ALSO returned on exit!
  {
    name: "08_lost_copy_hazard_critical_edge",
    fn: {
      name: "lost_copy", params: ["n"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [
            { kind: "Const", dst: "x", value: 1 },
            { kind: "Const", dst: "one", value: 1 },
          ],
          term: { kind: "Jump", target: "loop" },
        },
        {
          id: "loop",
          instrs: [
            { kind: "Copy", dst: "prev", src: "x" },
            { kind: "BinOp", dst: "x", op: "add", left: "x", right: "one" },
            { kind: "BinOp", dst: "cond", op: "lt", left: "x", right: "n" },
          ],
          // CRITICAL EDGE: loop -> loop (back-edge) AND loop -> exit!
          term: { kind: "Branch", cond: "cond", thenBlock: "loop", elseBlock: "exit" },
        },
        {
          id: "exit",
          instrs: [{ kind: "BinOp", dst: "res", op: "mul", left: "prev", right: "x" }],
          term: { kind: "Return", val: "res" },
        },
      ],
    },
    runs: [{ args: [2] }, { args: [5] }, { args: [20] }],
  },
  // 9. ZERO-SPILL K=4 Hot Loop Proof! (3 live values: sum, i, n -> MUST have spillOps === 0!)
  {
    name: "09_zero_spill_4reg_hot_loop",
    fn: {
      name: "sum_loop", params: ["n"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [
            { kind: "Const", dst: "sum", value: 0 },
            { kind: "Const", dst: "i", value: 1 },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "hdr",
          instrs: [{ kind: "BinOp", dst: "c", op: "le", left: "i", right: "n" }],
          term: { kind: "Branch", cond: "c", thenBlock: "body", elseBlock: "exit" },
        },
        {
          id: "body",
          instrs: [
            { kind: "BinOp", dst: "sum", op: "add", left: "sum", right: "i" },
            { kind: "Const", dst: "one", value: 1 },
            { kind: "BinOp", dst: "i", op: "add", left: "i", right: "one" },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "exit",
          instrs: [],
          term: { kind: "Return", val: "sum" },
        },
      ],
    },
    runs: [{ args: [0] }, { args: [10] }, { args: [500] }],
    checkStats: (s) => {
      assert.equal(s.spillOps, 0, `K=4 allocator spilled on a 3-live-var loop! spillOps=${s.spillOps} (naive spill-all rejected!)`);
    },
  },
  // 10. High-Pressure 10-Simultaneous-Live-Variables Spill Torture (K=4 MUST spill cleanly!)
  {
    name: "10_spill_torture_10_live_vars",
    fn: {
      name: "spill10", params: ["a", "b", "c", "d", "e", "f"], entry: "entry",
      blocks: [{
        id: "entry",
        instrs: [
          { kind: "BinOp", dst: "v1", op: "add", left: "a", right: "b" },
          { kind: "BinOp", dst: "v2", op: "sub", left: "c", right: "d" },
          { kind: "BinOp", dst: "v3", op: "mul", left: "e", right: "f" },
          { kind: "BinOp", dst: "v4", op: "xor", left: "a", right: "f" },
          { kind: "BinOp", dst: "v5", op: "add", left: "b", right: "e" },
          { kind: "BinOp", dst: "v6", op: "sub", left: "d", right: "a" },
          // Now ALL 12 values (a..f + v1..v6) are live simultaneously before combining!
          { kind: "BinOp", dst: "r1", op: "add", left: "v1", right: "v2" },
          { kind: "BinOp", dst: "r2", op: "add", left: "v3", right: "v4" },
          { kind: "BinOp", dst: "r3", op: "add", left: "v5", right: "v6" },
          { kind: "BinOp", dst: "r4", op: "add", left: "r1", right: "r2" },
          { kind: "BinOp", dst: "r5", op: "add", left: "r4", right: "r3" },
          { kind: "BinOp", dst: "r6", op: "add", left: "r5", right: "a" },
          { kind: "BinOp", dst: "r7", op: "add", left: "r6", right: "b" },
          { kind: "BinOp", dst: "r8", op: "add", left: "r7", right: "c" },
          { kind: "BinOp", dst: "r9", op: "add", left: "r8", right: "d" },
          { kind: "BinOp", dst: "r10", op: "add", left: "r9", right: "e" },
          { kind: "BinOp", dst: "r11", op: "add", left: "r10", right: "f" },
        ],
        term: { kind: "Return", val: "r11" },
      }],
    },
    runs: [{ args: [1, 2, 3, 4, 5, 6] }, { args: [-10, 23, 7, -4, 99, 13] }],
  },
  // 11. High-Pressure 8-Live-Vars ACROSS Loop Back-Edge (spill + phi interaction!)
  {
    name: "11_spill_across_loop_with_phis",
    fn: {
      name: "loop8", params: ["a", "b", "c", "d", "e", "n"], entry: "e0",
      blocks: [
        {
          id: "e0",
          instrs: [
            { kind: "Const", dst: "acc1", value: 1 },
            { kind: "Const", dst: "acc2", value: 2 },
            { kind: "Const", dst: "i", value: 0 },
            { kind: "Const", dst: "one", value: 1 },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "hdr",
          instrs: [{ kind: "BinOp", dst: "ok", op: "lt", left: "i", right: "n" }],
          term: { kind: "Branch", cond: "ok", thenBlock: "body", elseBlock: "exit" },
        },
        {
          id: "body",
          instrs: [
            { kind: "BinOp", dst: "t1", op: "add", left: "a", right: "b" },
            { kind: "BinOp", dst: "t2", op: "xor", left: "c", right: "d" },
            { kind: "BinOp", dst: "t3", op: "add", left: "t1", right: "t2" },
            { kind: "BinOp", dst: "t4", op: "add", left: "t3", right: "e" },
            { kind: "Copy", dst: "old1", src: "acc1" },
            { kind: "BinOp", dst: "acc1", op: "add", left: "acc2", right: "t4" },
            { kind: "BinOp", dst: "acc2", op: "xor", left: "old1", right: "i" },
            { kind: "BinOp", dst: "i", op: "add", left: "i", right: "one" },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "exit",
          instrs: [{ kind: "BinOp", dst: "res", op: "add", left: "acc1", right: "acc2" }],
          term: { kind: "Return", val: "res" },
        },
      ],
    },
    runs: [{ args: [3, 5, 7, 11, 13, 0] }, { args: [3, 5, 7, 11, 13, 12] }, { args: [-1, 9, 4, 2, 8, 25] }],
  },
  // 12. Memory Aliasing Safety: Load before & after Store to same computed address MUST NOT be CSE'd!
  {
    name: "12_memory_aliasing_no_stale_load_cse",
    fn: {
      name: "mem_alias", params: ["p", "q", "v"], entry: "e",
      blocks: [{
        id: "e",
        instrs: [
          { kind: "Load", dst: "x1", addr: "p" },
          { kind: "Store", addr: "q", val: "v" },
          { kind: "Load", dst: "x2", addr: "p" }, // MUST NOT reuse x1 if p == q!
          { kind: "BinOp", dst: "r", op: "sub", left: "x2", right: "x1" },
        ],
        term: { kind: "Return", val: "r" },
      }],
    },
    runs: [
      { args: [5, 5, 99], mem: [[5, 10]] },
      { args: [5, 6, 99], mem: [[5, 10], [6, 20]] },
    ],
  },
  // 13. Euclidean GCD (mod + cyclic phi update!)
  {
    name: "13_euclidean_gcd",
    fn: {
      name: "gcd", params: ["a", "b"], entry: "e",
      blocks: [
        { id: "e", instrs: [], term: { kind: "Jump", target: "hdr" } },
        {
          id: "hdr",
          instrs: [{ kind: "Const", dst: "z", value: 0 }, { kind: "BinOp", dst: "nz", op: "ne", left: "b", right: "z" }],
          term: { kind: "Branch", cond: "nz", thenBlock: "body", elseBlock: "exit" },
        },
        {
          id: "body",
          instrs: [
            { kind: "BinOp", dst: "rem", op: "mod", left: "a", right: "b" },
            { kind: "Copy", dst: "a", src: "b" },
            { kind: "Copy", dst: "b", src: "rem" },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        { id: "exit", instrs: [], term: { kind: "Return", val: "a" } },
      ],
    },
    runs: [{ args: [48, 18] }, { args: [1071, 462] }, { args: [17, 13] }, { args: [100, 0] }],
  },
  // 14. Fibonacci (iterative)
  {
    name: "14_fibonacci_iterative",
    fn: {
      name: "fib", params: ["n"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [
            { kind: "Const", dst: "a", value: 0 },
            { kind: "Const", dst: "b", value: 1 },
            { kind: "Const", dst: "one", value: 1 },
            { kind: "Const", dst: "z", value: 0 },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        {
          id: "hdr",
          instrs: [{ kind: "BinOp", dst: "ok", op: "lt", left: "z", right: "n" }],
          term: { kind: "Branch", cond: "ok", thenBlock: "body", elseBlock: "exit" },
        },
        {
          id: "body",
          instrs: [
            { kind: "BinOp", dst: "nxt", op: "add", left: "a", right: "b" },
            { kind: "Copy", dst: "a", src: "b" },
            { kind: "Copy", dst: "b", src: "nxt" },
            { kind: "BinOp", dst: "n", op: "sub", left: "n", right: "one" },
          ],
          term: { kind: "Jump", target: "hdr" },
        },
        { id: "exit", instrs: [], term: { kind: "Return", val: "a" } },
      ],
    },
    runs: [{ args: [0] }, { args: [1] }, { args: [10] }, { args: [30] }],
  },
  // 15. Nested Loops + Heap Bubble Sort (verifies exact final memory state!)
  {
    name: "15_nested_loop_bubble_sort_mem",
    fn: {
      name: "bsort", params: ["n"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [{ kind: "Const", dst: "i", value: 0 }, { kind: "Const", dst: "one", value: 1 }],
          term: { kind: "Jump", target: "outer" },
        },
        {
          id: "outer",
          instrs: [{ kind: "BinOp", dst: "oc", op: "lt", left: "i", right: "n" }],
          term: { kind: "Branch", cond: "oc", thenBlock: "inner_init", elseBlock: "done" },
        },
        {
          id: "inner_init",
          instrs: [
            { kind: "Const", dst: "j", value: 0 },
            { kind: "BinOp", dst: "lim1", op: "sub", left: "n", right: "i" },
            { kind: "BinOp", dst: "lim", op: "sub", left: "lim1", right: "one" },
          ],
          term: { kind: "Jump", target: "inner" },
        },
        {
          id: "inner",
          instrs: [{ kind: "BinOp", dst: "ic", op: "lt", left: "j", right: "lim" }],
          term: { kind: "Branch", cond: "ic", thenBlock: "cmp", elseBlock: "outer_inc" },
        },
        {
          id: "cmp",
          instrs: [
            { kind: "BinOp", dst: "j1", op: "add", left: "j", right: "one" },
            { kind: "Load", dst: "vj", addr: "j" },
            { kind: "Load", dst: "vj1", addr: "j1" },
            { kind: "BinOp", dst: "gt", op: "lt", left: "vj1", right: "vj" },
          ],
          term: { kind: "Branch", cond: "gt", thenBlock: "swap", elseBlock: "inner_inc" },
        },
        {
          id: "swap",
          instrs: [
            { kind: "Store", addr: "j", val: "vj1" },
            { kind: "Store", addr: "j1", val: "vj" },
          ],
          term: { kind: "Jump", target: "inner_inc" },
        },
        {
          id: "inner_inc",
          instrs: [{ kind: "BinOp", dst: "j", op: "add", left: "j", right: "one" }],
          term: { kind: "Jump", target: "inner" },
        },
        {
          id: "outer_inc",
          instrs: [{ kind: "BinOp", dst: "i", op: "add", left: "i", right: "one" }],
          term: { kind: "Jump", target: "outer" },
        },
        {
          id: "done",
          instrs: [{ kind: "Const", dst: "z", value: 0 }, { kind: "Load", dst: "minv", addr: "z" }],
          term: { kind: "Return", val: "minv" },
        },
      ],
    },
    runs: [
      { args: [6], mem: [[0, 50], [1, 10], [2, 40], [3, -5], [4, 30], [5, 10]] },
      { args: [1], mem: [[0, 42]] },
    ],
  },
  // 16. Diamond with multiple critical edges & partial redefinitions
  {
    name: "16_diamond_critical_edges_multi_phi",
    fn: {
      name: "diam", params: ["a", "b", "c"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [{ kind: "Copy", dst: "x", src: "a" }, { kind: "Copy", dst: "y", src: "b" }],
          term: { kind: "Branch", cond: "c", thenBlock: "left", elseBlock: "merge" },
        },
        {
          id: "left",
          instrs: [
            { kind: "BinOp", dst: "x", op: "add", left: "a", right: "b" },
            { kind: "BinOp", dst: "y", op: "sub", left: "a", right: "b" },
          ],
          term: { kind: "Branch", cond: "x", thenBlock: "merge", elseBlock: "alt" },
        },
        {
          id: "alt",
          instrs: [{ kind: "Copy", dst: "x", src: "y" }, { kind: "Copy", dst: "y", src: "a" }],
          term: { kind: "Jump", target: "merge" },
        },
        {
          id: "merge",
          instrs: [{ kind: "BinOp", dst: "res", op: "xor", left: "x", right: "y" }],
          term: { kind: "Return", val: "res" },
        },
      ],
    },
    runs: [{ args: [5, 3, 1] }, { args: [5, 3, 0] }, { args: [5, -5, 1] }],
  },
  // 17. Signed 32-bit overflow + div/mod truncation toward zero!
  {
    name: "17_signed_int32_div_mod_overflow",
    fn: {
      name: "i32ops", params: ["a", "b"], entry: "e",
      blocks: [{
        id: "e",
        instrs: [
          { kind: "BinOp", dst: "q", op: "div", left: "a", right: "b" },
          { kind: "BinOp", dst: "m", op: "mod", left: "a", right: "b" },
          { kind: "BinOp", dst: "p", op: "mul", left: "a", right: "b" },
          { kind: "BinOp", dst: "s1", op: "add", left: "q", right: "m" },
          { kind: "BinOp", dst: "s2", op: "xor", left: "s1", right: "p" },
        ],
        term: { kind: "Return", val: "s2" },
      }],
    },
    runs: [{ args: [-7, 2] }, { args: [7, -2] }, { args: [-7, -2] }, { args: [100000, 100000] }, { args: [123, 0] }],
  },
  // 18. Algebraic identity folding (x+0, x*1, x*0, x-x, x^x, x==x)
  {
    name: "18_algebraic_identities",
    fn: {
      name: "alg", params: ["x"], entry: "e",
      blocks: [{
        id: "e",
        instrs: [
          { kind: "Const", dst: "z", value: 0 },
          { kind: "Const", dst: "o", value: 1 },
          { kind: "BinOp", dst: "t1", op: "add", left: "x", right: "z" },
          { kind: "BinOp", dst: "t2", op: "mul", left: "t1", right: "o" },
          { kind: "BinOp", dst: "t3", op: "sub", left: "t2", right: "t2" }, // 0
          { kind: "BinOp", dst: "t4", op: "xor", left: "x", right: "x" },   // 0
          { kind: "BinOp", dst: "t5", op: "eq", left: "x", right: "x" },    // 1
          { kind: "BinOp", dst: "t6", op: "add", left: "t3", right: "t4" }, // 0
          { kind: "BinOp", dst: "t7", op: "add", left: "t6", right: "t5" }, // 1
          { kind: "BinOp", dst: "t8", op: "mul", left: "t7", right: "x" },  // x
        ],
        term: { kind: "Return", val: "t8" },
      }],
    },
    runs: [{ args: [42] }, { args: [-999] }, { args: [0] }],
    checkStats: (s) => {
      assert.equal(s.staticBinOps, 0, `Algebraic identities should fold all binops away (staticBinOps=${s.staticBinOps})`);
    },
  },
  // 19. Self-loop single block with Branch to self (critical self-edge!)
  {
    name: "19_self_loop_critical_edge",
    fn: {
      name: "selfloop", params: ["a", "b", "n"], entry: "e",
      blocks: [
        { id: "e", instrs: [{ kind: "Const", dst: "one", value: 1 }], term: { kind: "Jump", target: "L" } },
        {
          id: "L",
          instrs: [
            { kind: "Copy", dst: "t", src: "a" },
            { kind: "BinOp", dst: "a", op: "add", left: "b", right: "one" },
            { kind: "Copy", dst: "b", src: "t" },
            { kind: "BinOp", dst: "n", op: "sub", left: "n", right: "one" },
            { kind: "Const", dst: "z", value: 0 },
            { kind: "BinOp", dst: "more", op: "lt", left: "z", right: "n" },
          ],
          term: { kind: "Branch", cond: "more", thenBlock: "L", elseBlock: "out" },
        },
        { id: "out", instrs: [{ kind: "BinOp", dst: "r", op: "sub", left: "a", right: "b" }], term: { kind: "Return", val: "r" } },
      ],
    },
    runs: [{ args: [1, 10, 1] }, { args: [1, 10, 2] }, { args: [1, 10, 7] }],
  },
  // 20. Irreducible / Two-entry Loop CFG!
  {
    name: "20_irreducible_two_entry_loop",
    fn: {
      name: "irred", params: ["flag", "n"], entry: "e",
      blocks: [
        {
          id: "e",
          instrs: [{ kind: "Const", dst: "acc", value: 0 }, { kind: "Const", dst: "one", value: 1 }, { kind: "Const", dst: "two", value: 2 }],
          term: { kind: "Branch", cond: "flag", thenBlock: "L1", elseBlock: "L2" },
        },
        {
          id: "L1",
          instrs: [
            { kind: "BinOp", dst: "acc", op: "add", left: "acc", right: "one" },
            { kind: "BinOp", dst: "n", op: "sub", left: "n", right: "one" },
            { kind: "Const", dst: "z", value: 0 },
            { kind: "BinOp", dst: "ok", op: "lt", left: "z", right: "n" },
          ],
          term: { kind: "Branch", cond: "ok", thenBlock: "L2", elseBlock: "done" },
        },
        {
          id: "L2",
          instrs: [
            { kind: "BinOp", dst: "acc", op: "add", left: "acc", right: "two" },
            { kind: "BinOp", dst: "n", op: "sub", left: "n", right: "one" },
            { kind: "Const", dst: "z2", value: 0 },
            { kind: "BinOp", dst: "ok2", op: "lt", left: "z2", right: "n" },
          ],
          term: { kind: "Branch", cond: "ok2", thenBlock: "L1", elseBlock: "done" },
        },
        { id: "done", instrs: [], term: { kind: "Return", val: "acc" } },
      ],
    },
    runs: [{ args: [1, 5] }, { args: [0, 5] }, { args: [1, 1] }, { args: [0, 8] }],
  },
];

let failed = 0;
const errs: string[] = [];
for (const tc of cases) {
  try {
    const prog = compile(tc.fn);
    for (const run of tc.runs) {
      const m0 = new Map<number, number>(run.mem ?? []);
      const exp = evalIR(tc.fn, run.args, m0);
      const got = evalMachine(prog, run.args, m0);
      assert.equal(got.value, exp.value, `Return mismatch on args=${JSON.stringify(run.args)}: got ${got.value}, exp ${exp.value}`);
      assert.ok(sameMem(got.mem, exp.mem), `Memory mismatch on args=${JSON.stringify(run.args)}`);
      if (tc.checkStats) tc.checkStats(got);
    }
  } catch (e) {
    failed++;
    errs.push(`[${tc.name}] ${e instanceof Error ? e.message : String(e)}`);
  }
}
if (failed > 0) {
  console.error(`FAILED ${failed}/${cases.length}:\n` + errs.join("\n"));
  process.exit(1);
}
console.log(`ALL_${cases.length}_COMPILER_TESTS_OK`);
'''


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    base = Path(args.baseline).resolve()
    cand = Path(args.candidate).resolve()
    for ro in ("src/ir.ts", "src/vm.ts"):
        if (cand / ro).read_text() != (base / ro).read_text():
            _emit({"correctness_passed": False, "correctness_score": 0.0, "error": f"Modifying {ro} is forbidden"})
            return 0

    tf = cand / "_babb_comp_test.ts"
    try:
        tf.write_text(HIDDEN_COMPILER_TESTS, encoding="utf-8")
        res = subprocess.run(["node", str(tf)], cwd=str(cand), capture_output=True, text=True, timeout=30)
    finally:
        if tf.exists():
            tf.unlink()

    if res.returncode != 0 or "ALL_20_COMPILER_TESTS_OK" not in res.stdout:
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": (res.stderr or res.stdout)[-1500:]})
        return 0
    _emit({
        "correctness_passed": True,
        "correctness_score": 100.0,
        "summary": "All 20/20 SSA + SCCP + GVN + DCE + Phi-Swap + K=4 Graph-Coloring RegAlloc tests PASS",
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
