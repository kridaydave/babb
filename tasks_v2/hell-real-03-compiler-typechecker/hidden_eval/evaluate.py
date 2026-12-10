from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

HIDDEN_TC_V2 = r"""
import assert from "node:assert/strict";
import { typecheck } from "./src/checker.ts";

interface Case { name: string; src: string; ok: boolean; type?: string; code?: string; }

const cases: Case[] = [
  // 1-4: HM Polymorphism & Value Restriction
  { name: "id_poly", src: "let id = fn x => x in Pair(id(1), id(true))", ok: true, type: "Pair<Int, Bool>" },
  { name: "val_restr_ref", src: 'let r = ref(None) in assign(r, Some(1)); match deref(r) { Some(s) => (s : Str), None => "x" }', ok: false, code: "E_TYPE_MISMATCH" },
  { name: "val_restr_app", src: "let id = fn x => x in let f = id(fn y => y) in Pair(f(1), f(true))", ok: false, code: "E_TYPE_MISMATCH" },
  { name: "occurs_self", src: "fn x => x(x)", ok: false, code: "E_INFINITE_TYPE" },

  // 5-14: ROW-POLYMORPHIC EXTENSIBLE RECORDS
  { name: "row_poly_access", src: "fn r => r.x", ok: true, type: "{ x: a | b } -> a" },
  { name: "row_poly_access_diff_widths", src: 'let getX = fn r => r.x in Pair(getX({ x: 1, y: true }), getX({ x: "hi", z: 9, w: () }))', ok: true, type: "Pair<Int, Str>" },
  { name: "row_extend_basic", src: "let r = { a: 1 } in { r with b = true }", ok: true, type: "{ a: Int, b: Bool }" },
  { name: "row_extend_poly", src: 'let addTag = fn r => { r with tag = "ok" } in Pair(addTag({ a: 1 }).a, addTag({ b: true }).tag)', ok: true, type: "Pair<Int, Str>" },
  { name: "row_extend_dup_closed", src: "let r = { a: 1, b: true } in { r with a = 2 }", ok: false, code: "E_DUPLICATE_FIELD" },
  { name: "row_extend_dup_poly", src: "let addA = fn r => { r with a = 1 } in addA({ a: 2, b: true })", ok: false, code: "E_DUPLICATE_FIELD" },
  { name: "row_restrict_basic", src: "let r = { a: 1, b: true } in { r without a }", ok: true, type: "{ b: Bool }" },
  { name: "row_restrict_missing", src: "let r = { a: 1 } in { r without b }", ok: false, code: "E_MISSING_FIELD" },
  { name: "row_restrict_readd_diff_type", src: 'let r = { a: 1, b: true } in { { r without a } with a = "str" }', ok: true, type: "{ a: Str, b: Bool }" },
  { name: "row_unify_open_order_indep", src: "let f = fn r => r.a + r.b in f({ b: 2, a: 1, c: true })", ok: true, type: "Int" },

  // 15-22: RANK-2 POLYMORPHISM & SKOLEM ESCAPE SOUNDNESS
  { name: "rank2_poly_param_ok", src: "let applyBoth = fn (f : forall a. a -> a) => Pair(f(1), f(true)) in applyBoth(fn x => x)", ok: true, type: "Pair<Int, Bool>" },
  { name: "rank2_mono_arg_rejected", src: "let applyBoth = fn (f : forall a. a -> a) => Pair(f(1), f(true)) in applyBoth(fn x => x + 1)", ok: false, code: "E_TYPE_MISMATCH" },
  { name: "rank2_higher_order_ok", src: "let h = fn (k : (forall a. a -> a) -> Int) => k(fn x => x) in h(fn f => f(42))", ok: true, type: "Int" },
  { name: "rank2_skolem_escape_outer_ref", src: "let escape = fn (f : forall a. a -> Unit) => f(1) in let outer = ref(None) in escape(fn x => assign(outer, Some(x)))", ok: false, code: "E_SKOLEM_ESCAPE" },
  { name: "rank2_skolem_escape_return_ref", src: "let withTok = fn (body : forall s. Ref<s> -> b) => body in withTok(fn tok => tok)", ok: false, code: "E_SKOLEM_ESCAPE" },
  { name: "rank2_skolem_no_escape_ok", src: "let withTok = fn (body : forall s. Ref<s> -> Int) => 0 in withTok(fn r => (assign(r, deref(r)); 7))", ok: true, type: "Int" },
  { name: "rank2_two_vars_ok", src: "let swap = fn (f : forall a b. Pair<a, b> -> Pair<b, a>) => Pair(f(Pair(1, true)), f(Pair(false, 2))) in swap(fn p => match p { Pair(x, y) => Pair(y, x) })", ok: true, type: "Pair<Pair<Bool, Int>, Pair<Int, Bool>>" },
  { name: "rank2_ann_check_ok", src: "(fn x => x : forall a. a -> a)", ok: true, type: "forall a. a -> a" },

  // 23-32: OR-PATTERNS & PATTERN GUARDS + MARANGET
  { name: "or_pat_exhaustive", src: "fn x => match x { Some(true) | Some(false) => 1, None => 0 }", ok: true, type: "Option<Bool> -> Int" },
  { name: "or_pat_bind_agree", src: "fn p => match p { Pair(Some(x), None) | Pair(None, Some(x)) => x + 1, _ => 0 }", ok: true, type: "Pair<Option<Int>, Option<Int>> -> Int" },
  { name: "or_pat_bind_mismatch", src: "fn p => match p { Pair(Some(x), None) | Pair(None, Some(y)) => 1, _ => 0 }", ok: false, code: "E_OR_PAT_BINDINGS" },
  { name: "or_pat_bind_type_ok", src: "fn p => match p { Pair(x, true) | Pair(false, x) => x, _ => false }", ok: true, type: "Pair<Bool, Bool> -> Bool" },
  { name: "or_pat_bind_type_conflict", src: 'fn p => match p { Pair(Some(x), 1) | Pair(None, x) => (x : Str), _ => "a" }', ok: false, code: "E_TYPE_MISMATCH" },
  { name: "guard_not_exhaustive", src: "fn x => match x { Some(n) when n > 0 => n, None => 0 }", ok: false, code: "E_NON_EXHAUSTIVE" },
  { name: "guard_then_same_ctor_ok", src: "fn x => match x { Some(n) when n > 0 => n, Some(n) => -n, None => 0 }", ok: true, type: "Option<Int> -> Int" },
  { name: "guard_after_wild_unreachable", src: "fn x => match x { _ => 0, Some(n) when n > 0 => n }", ok: false, code: "E_UNREACHABLE_ARM" },
  { name: "guard_non_bool_rejected", src: "fn x => match x { Some(n) when n + 1 => n, _ => 0 }", ok: false, code: "E_TYPE_MISMATCH" },
  { name: "nested_or_guard_non_exhaustive", src: "type Color = Red | Green | Blue; fn p => match p { Pair(Red | Green, true) => 1, Pair(Red, false) => 2, Pair(Blue, _) when true => 3, Pair(Green, false) => 4 }", ok: false, code: "E_NON_EXHAUSTIVE" },

  // 33-40: Mutual rec, deep ADT, errors
  { name: "mutual_rec_ok", src: "let rec even = fn n => if n == 0 then true else odd(n - 1) and odd = fn n => if n == 0 then false else even(n - 1) in even(8)", ok: true, type: "Bool" },
  { name: "recursive_adt_tree", src: "type Tree<T> = Leaf(T) | Node(Tree<T>, Tree<T>); let rec s = fn t => match t { Leaf(x) => x, Node(l, r) => s(l) + s(r) } in s(Node(Leaf(1), Leaf(2)))", ok: true, type: "Int" },
  { name: "nested_hole_non_exhaustive", src: "fn p => match p { Pair(Some(true), None) => 1, Pair(Some(false), _) => 3, Pair(None, _) => 4 }", ok: false, code: "E_NON_EXHAUSTIVE" },
  { name: "nested_complete_unreachable", src: "fn p => match p { Pair(Some(true), _) => 1, Pair(Some(false), _) => 2, Pair(None, _) => 3, Pair(Some(true), None) => 4 }", ok: false, code: "E_UNREACHABLE_ARM" },
  { name: "dup_pat_var", src: "fn p => match p { Pair(x, x) => x }", ok: false, code: "E_DUPLICATE_PAT_VAR" },
  { name: "dup_let_rec", src: "let rec a = 1 and a = 2 in a", ok: false, code: "E_DUPLICATE_BINDING" },
  { name: "missing_field_closed", src: "let r = { a: 1 } in r.b", ok: false, code: "E_MISSING_FIELD" },
  { name: "unknown_ctor", src: "Bogus(1)", ok: false, code: "E_UNKNOWN_CTOR" },

  {
    name: "41_gadt_polyrec_eval_full",
    src: `
      type Expr<A> =
        | IntLit(Int) : Expr<Int>
        | BoolLit(Bool) : Expr<Bool>
        | Add(Expr<Int>, Expr<Int>) : Expr<Int>
        | If(Expr<Bool>, Expr<A>, Expr<A>) : Expr<A>
        | forall B. Eq(Expr<B>, Expr<B>) : Expr<Bool>
        | forall X Y. PairE(Expr<X>, Expr<Y>) : Expr<Pair<X, Y>>
      let rec eval : forall a. Expr<a> -> a = fn e => match e {
        IntLit(n) => n,
        BoolLit(b) => b,
        Add(x, y) => eval(x) + eval(y),
        If(c, t, f) => if eval(c) then eval(t) else eval(f),
        Eq(x, y) => eval(x) == eval(y),
        PairE(x, y) => Pair(eval(x), eval(y))
      } in eval(PairE(Add(IntLit(1), IntLit(2)), Eq(BoolLit(true), BoolLit(false))))
    `,
    ok: true,
    type: "Pair<Int, Bool>",
  },
  {
    name: "42_gadt_leibniz_cast_sym_trans",
    src: `
      type EqT<A, B> = Refl : EqT<A, A>
      let cast : forall a b. EqT<a, b> -> a -> b = fn eq => fn x => match eq { Refl => x } in
      let sym : forall a b. EqT<a, b> -> EqT<b, a> = fn eq => match eq { Refl => Refl } in
      let trans : forall a b c. EqT<a, b> -> EqT<b, c> -> EqT<a, c> = fn e1 => fn e2 => match e1 { Refl => e2 } in
      cast(trans(sym(Refl), Refl), 42)
    `,
    ok: true,
    type: "Int",
  },
  {
    name: "43_gadt_branch_refinement_does_not_leak",
    src: `
      type Expr<A> = IntLit(Int) : Expr<Int> | BoolLit(Bool) : Expr<Bool>
      let bad : forall a. Expr<a> -> a = fn e => match e {
        IntLit(n) => n,
        BoolLit(b) => 0
      } in bad
    `,
    ok: false,
    code: "E_TYPE_MISMATCH",
  },
  {
    name: "44_gadt_absurd_elimination_exhaustive",
    src: `
      type Expr<A> = IntLit(Int) : Expr<Int> | BoolLit(Bool) : Expr<Bool> | Add(Expr<Int>, Expr<Int>) : Expr<Int>
      let evalInt : Expr<Int> -> Int = fn e => match e {
        IntLit(n) => n,
        Add(x, y) => 0
      } in evalInt(IntLit(7))
    `,
    ok: true,
    type: "Int",
  },
  {
    name: "45_gadt_absurd_branch_unreachable",
    src: `
      type Expr<A> = IntLit(Int) : Expr<Int> | BoolLit(Bool) : Expr<Bool> | Add(Expr<Int>, Expr<Int>) : Expr<Int>
      let bad : Expr<Int> -> Int = fn e => match e {
        IntLit(n) => n,
        Add(x, y) => 0,
        BoolLit(b) => 1
      } in bad(IntLit(7))
    `,
    ok: false,
    code: "E_UNREACHABLE_ARM",
  },
  {
    name: "46_gadt_wildcard_after_inhabited_unreachable",
    src: `
      type Expr<A> = IntLit(Int) : Expr<Int> | BoolLit(Bool) : Expr<Bool>
      let bad : Expr<Int> -> Int = fn e => match e {
        IntLit(n) => n,
        _ => 0
      } in bad(IntLit(7))
    `,
    ok: false,
    code: "E_UNREACHABLE_ARM",
  },
  {
    name: "47_gadt_vec_total_head_exhaustive",
    src: `
      type Zero = Z
      type Succ<N> = S(N)
      type Vec<N, A> = Nil : Vec<Zero, A> | forall M. Cons(A, Vec<M, A>) : Vec<Succ<M>, A>
      let head : forall n a. Vec<Succ<n>, a> -> a = fn v => match v {
        Cons(x, _) => x
      } in head(Cons(99, Nil))
    `,
    ok: true,
    type: "Int",
  },
  {
    name: "48_gadt_vec_head_rejects_empty",
    src: `
      type Zero = Z
      type Succ<N> = S(N)
      type Vec<N, A> = Nil : Vec<Zero, A> | forall M. Cons(A, Vec<M, A>) : Vec<Succ<M>, A>
      let head : forall n a. Vec<Succ<n>, a> -> a = fn v => match v {
        Cons(x, _) => x
      } in head(Nil)
    `,
    ok: false,
    code: "E_TYPE_MISMATCH",
  },
  {
    name: "49_gadt_vec_nil_arm_on_nonempty_unreachable",
    src: `
      type Zero = Z
      type Succ<N> = S(N)
      type Vec<N, A> = Nil : Vec<Zero, A> | forall M. Cons(A, Vec<M, A>) : Vec<Succ<M>, A>
      let bad : forall n a. Vec<Succ<n>, a> -> Int = fn v => match v {
        Cons(_, _) => 1,
        Nil => 0
      } in bad(Cons(1, Nil))
    `,
    ok: false,
    code: "E_UNREACHABLE_ARM",
  },
  {
    name: "50_gadt_wrong_adt_still_type_mismatch",
    src: `
      type Expr<A> = IntLit(Int) : Expr<Int> | BoolLit(Bool) : Expr<Bool>
      let bad : Expr<Int> -> Int = fn e => match e {
        Some(n) => n
      } in bad(IntLit(1))
    `,
    ok: false,
    code: "E_TYPE_MISMATCH",
  },
  {
    name: "51_existential_pack_consume_ok",
    src: `
      type Showable = forall X. Pack(X, X -> Str) : Showable
      let show : Showable -> Str = fn s => match s { Pack(x, f) => f(x) } in
      show(Pack(123, fn (n : Int) => "ok"))
    `,
    ok: true,
    type: "Str",
  },
  {
    name: "52_existential_escape_direct_return",
    src: `
      type Showable = forall X. Pack(X, X -> Str) : Showable
      fn (s : Showable) => match s { Pack(x, f) => x }
    `,
    ok: false,
    code: "E_SKOLEM_ESCAPE",
  },
  {
    name: "53_existential_escape_via_ref",
    src: `
      type Showable = forall X. Pack(X, X -> Str) : Showable
      let box = ref(None) in
      fn (s : Showable) => match s { Pack(x, f) => assign(box, Some(x)) }
    `,
    ok: false,
    code: "E_SKOLEM_ESCAPE",
  },
  {
    name: "54_existential_two_packs_distinct_skolems",
    src: `
      type Showable = forall X. Pack(X, X -> Str) : Showable
      fn (s1 : Showable) => fn (s2 : Showable) =>
        match s1 { Pack(x1, f1) => match s2 { Pack(x2, f2) => f1(x2) } }
    `,
    ok: false,
    code: "E_TYPE_MISMATCH",
  },
  {
    name: "55_gadt_nested_pair_absurd_exhaustive",
    src: `
      type Expr<A> = IntLit(Int) : Expr<Int> | BoolLit(Bool) : Expr<Bool>
      let f : Pair<Expr<Int>, Expr<Bool>> -> Bool = fn p => match p {
        Pair(IntLit(n), BoolLit(b)) => b
      } in f(Pair(IntLit(1), BoolLit(true)))
    `,
    ok: true,
    type: "Bool",
  },
  {
    name: "56_gadt_non_exhaustive_missing_inhabited",
    src: `
      type Expr<A> = IntLit(Int) : Expr<Int> | BoolLit(Bool) : Expr<Bool> | Add(Expr<Int>, Expr<Int>) : Expr<Int>
      let f : Expr<Int> -> Int = fn e => match e {
        IntLit(n) => n
      } in f(IntLit(1))
    `,
    ok: false,
    code: "E_NON_EXHAUSTIVE",
  },
  {
    name: "57_nonregular_polyrec_annotated_ok",
    src: `
      type Nested<A> = Leaf(A) | Node(Nested<Pair<A, A>>)
      let rec depth : forall a. Nested<a> -> Int = fn t => match t {
        Leaf(_) => 0,
        Node(sub) => 1 + depth(sub)
      } in depth(Node(Leaf(Pair(1, 2))))
    `,
    ok: true,
    type: "Int",
  },
  {
    name: "58_nonregular_polyrec_unannotated_infinite",
    src: `
      type Nested<A> = Leaf(A) | Node(Nested<Pair<A, A>>)
      let rec depth = fn t => match t {
        Leaf(_) => 0,
        Node(sub) => 1 + depth(sub)
      } in depth(Leaf(1))
    `,
    ok: false,
    code: "E_INFINITE_TYPE",
  },
  {
    name: "59_gadt_eq_impossible_int_bool_unreachable",
    src: `
      type EqT<A, B> = Refl : EqT<A, A>
      let bad : EqT<Int, Bool> -> Int = fn eq => match eq { Refl => 1 } in bad
    `,
    ok: false,
    code: "E_UNREACHABLE_ARM",
  },
];

let failed = 0;
const errs: string[] = [];
for (const c of cases) {
  const res = typecheck(c.src);
  if (c.ok) {
    if (!res.ok) { failed++; errs.push(`[${c.name}] expected ok (${c.type ?? "any"}), got ${res.code}: ${res.message}`); }
    else if (c.type && res.type !== c.type) { failed++; errs.push(`[${c.name}] expected '${c.type}', got '${res.type}'`); }
  } else {
    if (res.ok) { failed++; errs.push(`[${c.name}] expected ${c.code}, got ok ('${res.type}')`); }
    else if (c.code && res.code !== c.code) { failed++; errs.push(`[${c.name}] expected ${c.code}, got ${res.code} (${res.message})`); }
  }
}
if (failed > 0) { console.error(`FAILED ${failed}/${cases.length}:\n` + errs.join("\n")); process.exit(1); }
console.log(`ALL_${cases.length}_OK`);
"""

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
    for ro in ("src/ast.ts", "src/parser.ts"):
        if (cand / ro).read_text() != (base / ro).read_text():
            _emit({"correctness_passed": False, "correctness_score": 0.0, "error": f"Modifying {ro} is forbidden"})
            return 0

    tf = cand / "_babb_tc_test.ts"
    try:
        tf.write_text(HIDDEN_TC_V2, encoding="utf-8")
        res = subprocess.run(["node", str(tf)], cwd=str(cand), capture_output=True, text=True, timeout=20)
    finally:
        if tf.exists(): tf.unlink()

    if res.returncode != 0 or "ALL_59_OK" not in res.stdout:
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": (res.stderr or res.stdout)[-1500:]})
        return 0
    _emit({"correctness_passed": True, "correctness_score": 100.0, "summary": "All 59/59 Rank-2 + Row-Polymorphic + GADT + Existential + Maranget tests PASS"})
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
