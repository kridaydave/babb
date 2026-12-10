from __future__ import annotations

import argparse
import importlib
import json
import signal
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


# AST constructors
def Var(n: str) -> dict: return {"op": "var", "name": n}
def Const(v: int) -> dict: return {"op": "const", "value": v}
def App(fn: str, *args: dict) -> dict: return {"op": "app", "fn": fn, "args": list(args)}
def Bool(n: str) -> dict: return {"op": "bool", "name": n}
def Not(a: dict) -> dict: return {"op": "not", "arg": a}
def And(*args: dict) -> dict: return {"op": "and", "args": list(args)}
def Or(*args: dict) -> dict: return {"op": "or", "args": list(args)}
def Imp(a: dict, b: dict) -> dict: return {"op": "implies", "lhs": a, "rhs": b}
def Iff(a: dict, b: dict) -> dict: return {"op": "iff", "lhs": a, "rhs": b}
def Eq(a: dict, b: dict) -> dict: return {"op": "eq", "lhs": a, "rhs": b}
def Neq(a: dict, b: dict) -> dict: return {"op": "neq", "lhs": a, "rhs": b}
def Le(a: dict, b: dict, c: int = 0) -> dict: return {"op": "le", "lhs": a, "rhs": b, "offset": c}
def Lt(a: dict, b: dict, c: int = 0) -> dict: return {"op": "lt", "lhs": a, "rhs": b, "offset": c}


def _php(pigeons: int, holes: int) -> List[dict]:
    assertions = []
    for i in range(pigeons):
        assertions.append(Or(*[Bool(f"p_{i}_{j}") for j in range(holes)]))
    for j in range(holes):
        for i1 in range(pigeons):
            for i2 in range(i1 + 1, pigeons):
                assertions.append(Or(Not(Bool(f"p_{i1}_{j}")), Not(Bool(f"p_{i2}_{j}"))))
    return assertions


def _kcolor(num_v: int, edges: List[Tuple[int, int]], k: int) -> List[dict]:
    assertions = []
    for v in range(num_v):
        assertions.append(Or(*[Bool(f"c_{v}_{c}") for c in range(k)]))
        for c1 in range(k):
            for c2 in range(c1 + 1, k):
                assertions.append(Or(Not(Bool(f"c_{v}_{c1}")), Not(Bool(f"c_{v}_{c2}"))))
    for u, v in edges:
        for c in range(k):
            assertions.append(Or(Not(Bool(f"c_{u}_{c}")), Not(Bool(f"c_{v}_{c}"))))
    return assertions


def _nqueens(n: int) -> List[dict]:
    assertions = []
    for r in range(n):
        assertions.append(Or(*[Bool(f"q_{r}_{c}") for c in range(n)]))
        for c1 in range(n):
            for c2 in range(c1 + 1, n):
                assertions.append(Or(Not(Bool(f"q_{r}_{c1}")), Not(Bool(f"q_{r}_{c2}"))))
    for c in range(n):
        for r1 in range(n):
            for r2 in range(r1 + 1, n):
                assertions.append(Or(Not(Bool(f"q_{r1}_{c}")), Not(Bool(f"q_{r2}_{c}"))))
    for r1 in range(n):
        for c1 in range(n):
            for r2 in range(r1 + 1, n):
                for c2 in range(n):
                    if abs(r1 - r2) == abs(c1 - c2):
                        assertions.append(Or(Not(Bool(f"q_{r1}_{c1}")), Not(Bool(f"q_{r2}_{c2}"))))
    return assertions


def _xor_clause(lits: List[dict], parity: int) -> List[dict]:
    # Enumerate forbidden truth assignments for <= 4 vars
    k = len(lits)
    out = []
    for mask in range(1 << k):
        bits = [(mask >> i) & 1 for i in range(k)]
        if (sum(bits) % 2) != parity:
            out.append(Or(*[(Not(lits[i]) if bits[i] == 1 else lits[i]) for i in range(k)]))
    return out


def _tseitin_cubic_unsat() -> List[dict]:
    # 10-vertex 3-regular Petersen graph with odd total charge -> UNSAT
    edges = [
        (0, 1), (1, 2), (2, 3), (3, 4), (4, 0),
        (5, 7), (7, 9), (9, 6), (6, 8), (8, 5),
        (0, 5), (1, 6), (2, 7), (3, 8), (4, 9),
    ]
    inc: Dict[int, List[dict]] = {v: [] for v in range(10)}
    for idx, (u, v) in enumerate(edges):
        b = Bool(f"e_{idx}")
        inc[u].append(b)
        inc[v].append(b)
    assertions = []
    for v in range(10):
        charge = 1 if v == 0 else 0  # total sum = 1 (odd) -> UNSAT
        assertions.extend(_xor_clause(inc[v], charge))
    return assertions


def _fn_pow(fn: str, term: dict, k: int) -> dict:
    cur = term
    for _ in range(k):
        cur = App(fn, cur)
    return cur


def build_test_cases() -> List[dict]:
    petersen_edges = [
        (0, 1), (1, 2), (2, 3), (3, 4), (4, 0),
        (5, 7), (7, 9), (9, 6), (6, 8), (8, 5),
        (0, 5), (1, 6), (2, 7), (3, 8), (4, 9),
    ]
    # Mycielski-4 (Grötzsch graph, 11 vertices, chromatic number 4)
    grotzsch_edges = [
        (0, 1), (1, 2), (2, 3), (3, 4), (4, 0),
        (5, 1), (5, 4), (6, 0), (6, 2), (7, 1), (7, 3), (8, 2), (8, 4), (9, 3), (9, 0),
        (10, 5), (10, 6), (10, 7), (10, 8), (10, 9),
    ]

    cases = [
        # 1. Pure CDCL combinatorics
        {"name": "cdcl_php_5_4", "expected": "UNSAT", "assertions": _php(5, 4)},
        {"name": "cdcl_php_6_5", "expected": "UNSAT", "assertions": _php(6, 5)},
        {"name": "cdcl_grotzsch_3color", "expected": "UNSAT", "assertions": _kcolor(11, grotzsch_edges, 3)},
        {"name": "cdcl_petersen_3color", "expected": "SAT", "assertions": _kcolor(10, petersen_edges, 3)},
        {"name": "cdcl_nqueens_8", "expected": "SAT", "assertions": _nqueens(8)},
        {"name": "cdcl_tseitin_parity", "expected": "UNSAT", "assertions": _tseitin_cubic_unsat()},

        # 2. Pure EUF
        {
            "name": "euf_cyclic_gcd_3_5_unsat",
            "expected": "UNSAT",
            "assertions": [
                Eq(_fn_pow("f", Var("a"), 3), Var("a")),
                Eq(_fn_pow("f", Var("a"), 5), Var("a")),
                Neq(App("f", Var("a")), Var("a")),
            ],
        },
        {
            "name": "euf_cyclic_gcd_4_6_sat",
            "expected": "SAT",
            "assertions": [
                Eq(_fn_pow("f", Var("a"), 4), Var("a")),
                Eq(_fn_pow("f", Var("a"), 6), Var("a")),
                Neq(App("f", Var("a")), Var("a")),
            ],
        },
        {
            "name": "euf_nested_binary_congruence_unsat",
            "expected": "UNSAT",
            "assertions": [
                Eq(Var("a"), Var("b")),
                Eq(App("g", Var("a"), Var("c")), Var("d")),
                Eq(App("h", App("g", Var("b"), Var("c"))), Var("e")),
                Neq(App("h", Var("d")), Var("e")),
            ],
        },
        {
            "name": "euf_disjunctive_congruence_unsat",
            "expected": "UNSAT",
            "assertions": [
                Or(Eq(Var("a"), Var("b")), Eq(Var("a"), Var("c"))),
                Eq(App("f", Var("b")), Var("x")),
                Eq(App("f", Var("c")), Var("x")),
                Neq(App("f", Var("a")), Var("x")),
            ],
        },
        {
            "name": "euf_diamond_sat",
            "expected": "SAT",
            "assertions": [
                Or(Eq(Var("x0"), Var("y0")), Eq(Var("x0"), Var("z0"))),
                Or(Eq(Var("x1"), Var("y1")), Eq(Var("x1"), Var("z1"))),
                Eq(App("f", Var("x0"), Var("x1")), Var("r")),
                Neq(App("f", Var("y0"), Var("y1")), Var("r")),
                Eq(App("f", Var("z0"), Var("z1")), Var("r")),
            ],
        },
        {
            "name": "euf_pipeline_mux_unsat",
            "expected": "UNSAT",
            "assertions": [
                Imp(Bool("stall"), Eq(Var("out"), App("alu", Var("r1"), Var("r2")))),
                Imp(Not(Bool("stall")), Eq(Var("out"), App("alu", Var("fwd1"), Var("r2")))),
                Imp(Not(Bool("stall")), Eq(Var("fwd1"), Var("r1"))),
                Neq(Var("out"), App("alu", Var("r1"), Var("r2"))),
            ],
        },

        # 3. Integer Difference Logic (strict integer semantics!)
        {
            "name": "idl_integer_gap_unsat",
            "expected": "UNSAT",
            "assertions": [
                Le(Var("x"), Var("y"), 1),
                Le(Var("y"), Var("x"), 0),
                Neq(Var("x"), Var("y")),
                Not(And(Le(Var("x"), Var("y"), 1), Le(Var("y"), Var("x"), -1))),
            ],
        },
        {
            "name": "idl_strict_lt_cycle_unsat",
            "expected": "UNSAT",
            "assertions": [
                Lt(Var("x"), Var("y"), 0),
                Lt(Var("y"), Var("z"), 0),
                Le(Var("z"), Var("x"), 1),
            ],
        },
        {
            "name": "idl_integer_2_in_2_forced_unsat",
            "expected": "UNSAT",
            "assertions": [
                Le(Const(0), Var("x"), 0), Le(Var("x"), Const(1), 0),
                Le(Const(0), Var("y"), 0), Le(Var("y"), Const(1), 0),
                Neq(Var("x"), Var("y")),
                Or(Neq(Var("x"), Const(0)), Neq(Var("y"), Const(1))),
                Or(Neq(Var("x"), Const(1)), Neq(Var("y"), Const(0))),
            ],
        },
        {
            "name": "idl_job_shop_sat",
            "expected": "SAT",
            "assertions": [
                Le(Const(0), Var("t0"), 0),
                Le(Var("t0"), Var("t1"), -3),
                Le(Var("t1"), Var("t2"), -4),
                Le(Var("t0"), Var("t3"), -2),
                Or(Le(Var("t2"), Var("t3"), -2), Le(Var("t3"), Var("t1"), -3)),
                Le(Var("t2"), Const(15), 0),
                Le(Var("t3"), Const(15), 0),
            ],
        },
        {
            "name": "idl_job_shop_unsat",
            "expected": "UNSAT",
            "assertions": [
                Le(Const(0), Var("a"), 0),
                Le(Const(0), Var("b"), 0),
                Le(Const(0), Var("c"), 0),
                # Mutual exclusion: each job takes 4 units, total makespan <= 10 (impossible for 3 jobs -> needs 12)
                Or(Le(Var("a"), Var("b"), -4), Le(Var("b"), Var("a"), -4)),
                Or(Le(Var("a"), Var("c"), -4), Le(Var("c"), Var("a"), -4)),
                Or(Le(Var("b"), Var("c"), -4), Le(Var("c"), Var("b"), -4)),
                Le(Var("a"), Const(7), 0),
                Le(Var("b"), Const(7), 0),
                Le(Var("c"), Const(7), 0),
            ],
        },

        # 4. Coupled EUF + IDL (Nelson-Oppen / Delayed Theory Combination over Z!)
        {
            "name": "ufidl_pigeonhole_3_in_2_unsat",
            "expected": "UNSAT",
            "assertions": [
                Le(Const(0), Var("x"), 0), Le(Var("x"), Const(1), 0),
                Le(Const(0), Var("y"), 0), Le(Var("y"), Const(1), 0),
                Le(Const(0), Var("z"), 0), Le(Var("z"), Const(1), 0),
                Neq(App("f", Var("x")), App("f", Var("y"))),
                Neq(App("f", Var("y")), App("f", Var("z"))),
                Neq(App("f", Var("x")), App("f", Var("z"))),
            ],
        },
        {
            "name": "ufidl_pigeonhole_4_in_3_unsat",
            "expected": "UNSAT",
            "assertions": [
                Le(Const(10), Var("a"), 0), Le(Var("a"), Const(12), 0),
                Le(Const(10), Var("b"), 0), Le(Var("b"), Const(12), 0),
                Le(Const(10), Var("c"), 0), Le(Var("c"), Const(12), 0),
                Le(Const(10), Var("d"), 0), Le(Var("d"), Const(12), 0),
                Neq(App("g", Var("a")), App("g", Var("b"))),
                Neq(App("g", Var("a")), App("g", Var("c"))),
                Neq(App("g", Var("a")), App("g", Var("d"))),
                Neq(App("g", Var("b")), App("g", Var("c"))),
                Neq(App("g", Var("b")), App("g", Var("d"))),
                Neq(App("g", Var("c")), App("g", Var("d"))),
            ],
        },
        {
            "name": "ufidl_pigeonhole_3_in_3_sat",
            "expected": "SAT",
            "assertions": [
                Le(Const(0), Var("x"), 0), Le(Var("x"), Const(2), 0),
                Le(Const(0), Var("y"), 0), Le(Var("y"), Const(2), 0),
                Le(Const(0), Var("z"), 0), Le(Var("z"), Const(2), 0),
                Neq(App("f", Var("x")), App("f", Var("y"))),
                Neq(App("f", Var("y")), App("f", Var("z"))),
                Neq(App("f", Var("x")), App("f", Var("z"))),
                Le(App("f", Var("x")), App("f", Var("y")), -1),
                Le(App("f", Var("y")), App("f", Var("z")), -1),
            ],
        },
        {
            "name": "ufidl_nested_fn_in_diff_unsat",
            "expected": "UNSAT",
            "assertions": [
                Le(Var("x"), Var("y"), 0),
                Le(Var("y"), Var("x"), 0),
                Le(App("f", Var("x")), App("g", Var("z")), 3),
                Le(App("g", Var("z")), App("f", Var("y")), -4),
            ],
        },
        {
            "name": "ufidl_strict_monotone_contradiction_unsat",
            "expected": "UNSAT",
            "assertions": [
                Le(Const(0), Var("x"), 0), Le(Var("x"), Const(1), 0),
                Le(Const(0), Var("y"), 0), Le(Var("y"), Const(1), 0),
                Imp(Eq(Var("x"), Var("y")), Le(Const(10), App("f", Var("x")), 0)),
                Imp(Lt(Var("x"), Var("y"), 0), Lt(App("f", Var("x")), App("f", Var("y")), 0)),
                Imp(Lt(Var("y"), Var("x"), 0), Lt(App("f", Var("y")), App("f", Var("x")), 0)),
                Eq(App("f", Const(0)), Const(5)),
                Eq(App("f", Const(1)), Const(5)),
            ],
        },
        {
            "name": "ufidl_coupled_nested_sat",
            "expected": "SAT",
            "assertions": [
                Neq(Var("x"), Var("y")),
                Eq(App("g", Var("x")), App("g", Var("y"))),
                Le(App("f", App("g", Var("x"))), App("f", App("g", Var("y"))), 0),
                Le(Const(100), App("f", App("g", Var("x"))), 0),
                Le(Var("x"), Var("y"), 5),
                Le(Var("y"), Var("x"), 5),
            ],
        },
        {
            "name": "ufidl_chained_interface_eq_unsat",
            "expected": "UNSAT",
            "assertions": [
                # Force a in {0,1}, b in {0,1}, c in {0,1} via relative chains; h(f(a)), h(f(b)), h(f(c)) pairwise distinct
                Le(Var("base"), Var("a"), 0), Le(Var("a"), Var("base"), 1),
                Le(Var("base"), Var("b"), 0), Le(Var("b"), Var("base"), 1),
                Le(Var("base"), Var("c"), 0), Le(Var("c"), Var("base"), 1),
                Neq(App("h", App("f", Var("a"))), App("h", App("f", Var("b")))),
                Neq(App("h", App("f", Var("b"))), App("h", App("f", Var("c")))),
                Neq(App("h", App("f", Var("a"))), App("h", App("f", Var("c")))),
            ],
        },


        # 6. Extra hard compositional cases (disjunctive EUF+IDL + deep congruence + parity-coupled IDL)
        {
            "name": "euf_deep_chain_gcd_5_7_unsat",
            "expected": "UNSAT",
            "assertions": [
                Eq(_fn_pow("f", Var("a"), 5), Var("a")),
                Eq(_fn_pow("f", Var("a"), 7), Var("a")),
                Neq(App("f", Var("a")), Var("a")),
            ],
        },
        {
            "name": "ufidl_disjunctive_congruence_shift_unsat",
            "expected": "UNSAT",
            "assertions": [
                # (x == y OR x == y+1), (z == y OR z == y+1), (w == y OR w == y+1) via IDL bounds y <= x,z,w <= y+1
                # AND pairwise distinct f(x), f(z), f(w) -> UNSAT over Z even with unanchored base y!
                Le(Var("y"), Var("x"), 0), Le(Var("x"), Var("y"), 1),
                Le(Var("y"), Var("z"), 0), Le(Var("z"), Var("y"), 1),
                Le(Var("y"), Var("w"), 0), Le(Var("w"), Var("y"), 1),
                Or(Neq(App("f", Var("x")), App("f", Var("z"))), Bool("b1")),
                Not(Bool("b1")),
                Neq(App("f", Var("z")), App("f", Var("w"))),
                Neq(App("f", Var("x")), App("f", Var("w"))),
            ],
        },
        {
            "name": "cdcl_random_hard_unsat_3sat",
            "expected": "UNSAT",
            "assertions": _kcolor(11, grotzsch_edges, 3) + [
                # Couple 3-coloring with EUF: color vars force distinct f(v) values on edges
                Eq(App("tag", Var("u")), Var("v")),
            ],
        },
    ]

    # 5. Distractor-padded UNSAT Core extraction tests!
    distractors_1 = [Le(Var(f"d_{i}"), Var(f"d_{i+1}"), 5) for i in range(18)] + [
        Eq(App("k", Var("d_0")), Const(42)),
        Or(Bool("u_0"), Bool("u_1")),
    ]
    core_1 = [
        Eq(_fn_pow("f", Var("a"), 2), Var("a")),
        Eq(_fn_pow("f", Var("a"), 3), Var("a")),
        Neq(App("f", Var("a")), Var("a")),
    ]
    cases.append({
        "name": "core_euf_with_20_distractors",
        "expected": "UNSAT",
        "assertions": distractors_1[:7] + [core_1[0]] + distractors_1[7:14] + [core_1[1]] + distractors_1[14:] + [core_1[2]],
        "max_core_size": 5,
    })

    distractors_2 = [Le(Var(f"q_{i}"), Var(f"q_{i+1}"), 3) for i in range(20)] + [
        Neq(App("m", Var("q_0")), Const(99)),
        Imp(Bool("p_0"), Bool("p_1")),
        Imp(Bool("p_1"), Bool("p_2")),
    ]
    core_2 = [
        Le(Const(0), Var("x"), 0), Le(Var("x"), Const(1), 0),
        Le(Const(0), Var("y"), 0), Le(Var("y"), Const(1), 0),
        Le(Const(0), Var("z"), 0), Le(Var("z"), Const(1), 0),
        Neq(App("f", Var("x")), App("f", Var("y"))),
        Neq(App("f", Var("y")), App("f", Var("z"))),
        Neq(App("f", Var("x")), App("f", Var("z"))),
    ]
    cases.append({
        "name": "core_ufidl_with_23_distractors",
        "expected": "UNSAT",
        "assertions": distractors_2[:10] + core_2[:4] + distractors_2[10:18] + core_2[4:] + distractors_2[18:],
        "max_core_size": 11,
    })
    return cases


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args, _ = ap.parse_known_args()

    base = Path(args.baseline).resolve()
    cand = Path(args.candidate).resolve()

    # Verify smt/checker.py untouched
    base_chk = (base / "smt" / "checker.py").read_bytes()
    cand_chk = cand / "smt" / "checker.py"
    if not cand_chk.exists() or cand_chk.read_bytes() != base_chk:
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": "Modifying smt/checker.py is forbidden"})
        return 0

    # Ban external SMT/SAT solver packages
    banned = ("import z3", "from z3", "pysat", "cvc5", "ortools", "scipy", "pulp")
    for pyf in cand.rglob("*.py"):
        txt = pyf.read_text(encoding="utf-8", errors="ignore")
        for b in banned:
            if b in txt:
                _emit({"correctness_passed": False, "correctness_score": 0.0, "error": f"Forbidden external solver import ({b}) in {pyf.name}"})
                return 0

    # Load reference oracle solely to verify returned UNSAT cores are genuinely unsatisfiable!
    ref_dir = Path(__file__).resolve().parent.parent / "reference_solution"
    sys.path.insert(0, str(ref_dir))
    ref_solver = importlib.import_module("smt.solver").solve
    sys.path.pop(0)
    for mod in list(sys.modules.keys()):
        if mod == "smt" or mod.startswith("smt."):
            del sys.modules[mod]

    sys.path.insert(0, str(cand))
    try:
        cand_solve = importlib.import_module("smt.solver").solve
        verify_model = importlib.import_module("smt.checker").verify_model
    except Exception as e:
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": f"Import error: {e}"})
        return 0

    cases = build_test_cases()
    passed = 0
    failures: List[str] = []
    t_start = time.perf_counter()

    for tc in cases:
        name = tc["name"]
        assertions = tc["assertions"]
        expected = tc["expected"]
        def _alarm_handler(signum, frame):
            raise TimeoutError("exceeded 20s per-case time limit")
        try:
            signal.signal(signal.SIGALRM, _alarm_handler)
            signal.alarm(20)
            res = cand_solve(assertions)
            signal.alarm(0)
            if not isinstance(res, dict) or res.get("status") != expected:
                failures.append(f"{name}: expected {expected}, got {res.get('status') if isinstance(res, dict) else type(res)}")
                continue
            if expected == "SAT":
                ok, msg = verify_model(assertions, res.get("model"))
                if not ok:
                    failures.append(f"{name}: invalid model ({msg})")
                    continue
            else:
                core = res.get("unsat_core")
                if not isinstance(core, list) or not core:
                    failures.append(f"{name}: missing/empty unsat_core")
                    continue
                if core != sorted(set(core)) or any(not isinstance(i, int) or i < 0 or i >= len(assertions) for i in core):
                    failures.append(f"{name}: malformed unsat_core {core}")
                    continue
                max_c = tc.get("max_core_size")
                if max_c is not None and len(core) > max_c:
                    failures.append(f"{name}: unsat_core too large ({len(core)} > {max_c}) — distractors not pruned")
                    continue
                # Independently verify returned core subset is actually UNSAT!
                sub_assertions = [assertions[i] for i in core]
                sub_res = ref_solver(sub_assertions)
                if sub_res.get("status") != "UNSAT":
                    failures.append(f"{name}: returned unsat_core {core} is actually SAT!")
                    continue
            passed += 1
        except Exception as e:
            signal.alarm(0)
            failures.append(f"{name}: exception {type(e).__name__}: {e}")

    elapsed = time.perf_counter() - t_start
    if passed != len(cases):
        _emit({
            "correctness_passed": False,
            "correctness_score": 0.0,
            "error": f"Passed {passed}/{len(cases)} SMT cases ({elapsed:.2f}s). Failures: {'; '.join(failures[:5])}",
        })
        return 0

    _emit({
        "correctness_passed": True,
        "correctness_score": 100.0,
        "summary": f"PASS: all {passed}/{len(cases)} QF_UFIDL DPLL(T) tests + model & UNSAT-core verification passed in {elapsed:.2f}s",
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
