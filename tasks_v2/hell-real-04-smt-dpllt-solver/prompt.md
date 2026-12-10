# Task: DPLL(T) SMT Solver for `QF_UFIDL` (Pure Python)

Implement a sound, complete, fast **DPLL(T) SMT Solver** in pure Python (standard library ONLY — no third-party solver packages) for **Quantifier-Free Uninterpreted Functions + Integer Difference Logic (`QF_UFIDL`)** in `smt/solver.py`.

## Input AST Specification
`solve(assertions: list[dict]) -> dict` receives a list of top-level Boolean formula dicts whose conjunction is to be checked for satisfiability over **integers ($\mathbb{Z}$)** and total uninterpreted functions $f: \mathbb{Z}^k \to \mathbb{Z}$.

### Term nodes (evaluate to `int`):
- `{"op": "var", "name": str}` — integer variable
- `{"op": "const", "value": int}` — integer literal
- `{"op": "app", "fn": str, "args": list[term]}` — uninterpreted function application (arity $k \ge 1$)

### Formula nodes (evaluate to `bool`):
- `{"op": "bool", "name": str}` — Boolean variable
- `{"op": "true"}` / `{"op": "false"}`
- `{"op": "not", "arg": formula}`
- `{"op": "and", "args": list[formula]}`
- `{"op": "or", "args": list[formula]}`
- `{"op": "implies", "lhs": formula, "rhs": formula}`
- `{"op": "iff", "lhs": formula, "rhs": formula}`
- `{"op": "eq", "lhs": term, "rhs": term}` — $t_1 = t_2$
- `{"op": "neq", "lhs": term, "rhs": term}` — $t_1 \neq t_2$
- `{"op": "le", "lhs": term, "rhs": term, "offset": int}` — $t_1 - t_2 \le \text{offset}$
- `{"op": "lt", "lhs": term, "rhs": term, "offset": int}` — $t_1 - t_2 < \text{offset}$ (equivalently $t_1 - t_2 \le \text{offset} - 1$ over $\mathbb{Z}$)

Note: `lhs` and `rhs` in `eq`, `neq`, `le`, `lt` may be **arbitrary terms** (variables, constants, or nested function applications such as `f(g(x)) - h(y) <= 3`).

## Return Contract
### When Satisfiable:
```python
{
    "status": "SAT",
    "model": {
        "bools": {"p": True, ...},       # bool assignment for all bool vars in assertions
        "vars": {"x": 0, ...},           # int assignment for all int vars in assertions
        "funcs": {
            "f": [([arg0, ...], result_int), ...]  # consistent mapping covering every evaluated application
        },
    },
}
```
The evaluator checks your model directly by recursively evaluating every assertion under `model`; all assertions must evaluate to `True` and every function table must be consistent (identical argument tuples must always map to the same integer result).

### When Unsatisfiable:
```python
{
    "status": "UNSAT",
    "unsat_core": [0, 3, 5],  # sorted, deduplicated 0-based indices into `assertions`
}
```
The subset `[assertions[i] for i in unsat_core]` MUST itself be unsatisfiable, and must exclude irrelevant distractor assertions (assumption-based UNSAT core extraction).

## Required Capabilities
1. **Industrial-strength Boolean Core (CDCL):** Must solve non-trivial Boolean combinatorics (graph coloring, pigeonhole, Tseitin parity, circuit equivalence) quickly within seconds (naive backtracking will time out).
2. **Uninterpreted Functions (EUF):** Full reflexivity, symmetry, transitivity, and arbitrarily nested congruence closure (including non-trivial cyclic congruence like $f^3(a) = a \land f^5(a) = a \land f(a) \neq a$).
3. **Integer Difference Logic (IDL):** Exact integer semantics ($\mathbb{Z}$, NOT $\mathbb{R}$), negative-cycle conflict explanation, and strict inequalities (`<`).
4. **Full Theory Combination (`EUF + IDL` over $\mathbb{Z}$):** Must handle tight integer-domain / interface-equality interaction between IDL and EUF (e.g., bounded integer pigeonhole forcing equalities across uninterpreted function arguments, nested `f(x) - f(y) <= c`, etc.).
5. **Model Generation & UNSAT Cores:** Exact models on SAT and genuinely pruned UNSAT cores on UNSAT.

## Verification
Run the smoke suite:
```bash
python3 -m unittest discover -s tests -v
```
Do not modify `smt/checker.py`. Pure Python standard library only.
