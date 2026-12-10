import unittest
from smt.solver import solve
from smt.checker import verify_model


def Var(name): return {"op": "var", "name": name}
def Const(v): return {"op": "const", "value": v}
def App(fn, *args): return {"op": "app", "fn": fn, "args": list(args)}
def Eq(a, b): return {"op": "eq", "lhs": a, "rhs": b}
def Neq(a, b): return {"op": "neq", "lhs": a, "rhs": b}
def Le(a, b, c=0): return {"op": "le", "lhs": a, "rhs": b, "offset": c}


class TestSmoke(unittest.TestCase):
    def test_simple_sat(self):
        assertions = [Le(Var("x"), Var("y"), 2), Le(Var("y"), Var("x"), -1), Eq(App("f", Var("x")), Const(10))]
        res = solve(assertions)
        self.assertEqual(res["status"], "SAT")
        ok, msg = verify_model(assertions, res["model"])
        self.assertTrue(ok, msg)

    def test_simple_unsat(self):
        assertions = [
            Le(Var("x"), Var("y"), 0),
            Le(Var("y"), Var("x"), 0),
            Neq(App("f", Var("x")), App("f", Var("y"))),
        ]
        res = solve(assertions)
        self.assertEqual(res["status"], "UNSAT")
        self.assertEqual(res["unsat_core"], [0, 1, 2])


if __name__ == "__main__":
    unittest.main()
