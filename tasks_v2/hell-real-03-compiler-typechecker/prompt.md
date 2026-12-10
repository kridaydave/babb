# Task: Implement a Sound Rank-2 + Row-Polymorphic + GADT + Maranget Typechecker (TypeScript)

You are given a complete, tested lexer, parser, and AST (`src/ast.ts`, `src/parser.ts`) for **BabbLang v2.2**. Your job is to implement `typecheck(source: string): CheckResult` in `src/checker.ts`.

## Type System Rules (ALL 10 Invariants Strictly Verified on 59 Hidden Programs!)
1. **Primitives & Operators:** `Int`, `Bool`, `Str`, `Unit` (`()`), arithmetic `+`/`-`/`*`, comparisons `<`/`<=`/`>`/`>=`, equality `==`/`!=` (unifies operands), booleans `&&`/`||`/`!`, `if cond then e1 else e2`.
2. **Hindley-Milner `let`-Polymorphism + Value Restriction + Occurs Check:**
   - Unannotated `let x = e1 in e2`: syntactic values (literals, vars, lambdas, ctors/records/record-extensions/restrictions/annotations of values) generalize free type vars not escaping enclosing scope; **non-values** (calls, `ref(...)`, `deref`, `match`, `if`) MUST NOT generalize!
   - Annotated `let x : T = e1 in e2`: checks `e1` against `T` (including `forall` skolemization) and binds `x : T`.
   - Occurs check (both ordinary types AND row variables!) MUST return `"E_INFINITE_TYPE"`.
3. **Mutable References & Sequencing:** `ref(e): Ref<T>`, `deref(r): T`, `assign(r, v): Unit`, `e1; e2`.
4. **Mutual & Polymorphic Recursion:**
   - `let rec f = e1 and g = e2 in body` (duplicate names -> `"E_DUPLICATE_BINDING"`).
   - **Polymorphic Recursion:** When a `let rec` binding carries an explicit type annotation `let rec f : forall a. ... = e1 in body`, `f` is bound at its full polymorphic type inside its OWN recursive body (enabling recursive calls at distinct type instantiations, e.g., `eval : forall a. Expr<a> -> a` calling `eval` at `Expr<Int>` and `Expr<Bool>`, or `depth : forall a. Nested<a> -> Int` on non-regular ADTs!), and `e1` is bidirectionally checked against that annotation.
5. **Row-Polymorphic Extensible Records (Unique Labels, Open & Closed Rows!):**
   - Closed record literal `{ a: 1, b: true }` (duplicate field -> `"E_DUPLICATE_FIELD"`).
   - Polymorphic field access `e.x` (`{ x: a | b } -> a`; closed missing field -> `"E_MISSING_FIELD"`; non-record -> `"E_TYPE_MISMATCH"`).
   - Record extension `{ base with x = expr }` enforces lacks constraint (already has `x` -> `"E_DUPLICATE_FIELD"`, preserved across `let`-generalization!).
   - Record restriction `{ base without x }` requires `x` (closed missing -> `"E_MISSING_FIELD"`).
   - Row unification handles shared labels, tail rewriting, closed-row mismatches (`"E_TYPE_MISMATCH"`), and row occurs (`"E_INFINITE_TYPE"`).
6. **First-Class Rank-2 Polymorphism & Skolem Escape Check:**
   - Annotations `forall a b. T` on lambda parameters (`fn (f : forall a. a -> a) => ...`), `let`/`let rec` bindings, and `(e : T)`.
   - Checking against `forall a. T` introduces a fresh rigid **skolem** at `level + 1`; if a skolem leaks into the return type, an outer `TVar`, or outer `env`/`Ref` -> `"E_SKOLEM_ESCAPE"`.
   - Polymorphic function arguments check contravariantly in parameters and covariantly in return type.
7. **GADTs, Existentials, & Scoped Local Type-Equality Refinement:**
   - Type declarations support GADT return annotations and constructor-scoped existentials:
     ```
     type Expr<A> =
       | IntLit(Int) : Expr<Int>
       | BoolLit(Bool) : Expr<Bool>
       | Add(Expr<Int>, Expr<Int>) : Expr<Int>
       | If(Expr<Bool>, Expr<A>, Expr<A>) : Expr<A>
       | forall B. Eq(Expr<B>, Expr<B>) : Expr<Bool>
       | forall X Y. PairE(Expr<X>, Expr<Y>) : Expr<Pair<X, Y>>
     ```
   - **Construction (`ECtor`):** Universal type parameters and constructor existentials are instantiated with fresh type vars; arguments are checked against parameter types and the expression has the instantiated GADT return type (`Expr<Int>`, `Expr<Bool>`, `Expr<Pair<X, Y>>`, etc.).
   - **Pattern Matching (`EMatch`) — Existential Skolemization:** Destructuring a constructor with `forall X ...` introduces fresh rigid **skolems** for each existential at `branchLevel = level + 1`. Any existential escaping the match arm's return type or an outer variable/ref MUST return `"E_SKOLEM_ESCAPE"`.
   - **Pattern Matching (`EMatch`) — Local Scoped Type-Equality Refinement:** When matching a scrutinee `D<S_1, ..., S_k>` against a GADT constructor returning `D<R_1, ..., R_k>`, equations `S_i ~ R_i` may refine enclosing **skolems** (e.g., `sk_a ~ Int` inside `IntLit`, `sk_a ~ Pair<sk_x, sk_y>` inside `PairE`, `sk_a ~ sk_b` inside `Refl : EqT<A, A>`) **strictly within that branch's scope** (never leaking to sibling branches or outside the `match`!). Bidirectional checking (`check(match, expected)`) checks each arm's body against `expected` under that arm's local equalities (supporting Leibniz cast/sym/trans and polymorphic GADT evaluators!).
   - **Wrong ADT vs. Absurd GADT Index:** Matching a constructor belonging to a *different* ADT (e.g., `Some(x)` on `Expr<Int>`) returns `"E_TYPE_MISMATCH"`. Matching a constructor of the *same* ADT whose GADT return indices are **unsatisfiable** against the scrutinee type (e.g., `BoolLit(_)` on `Expr<Int>`, `Nil` on `Vec<Succ<n>, a>`, or `Refl` on `EqT<Int, Bool>`) is an **uninhabited/absurd arm** and MUST return `"E_UNREACHABLE_ARM"`!
8. **Or-Patterns (`p1 | p2`) & Pattern Guards (`p when guard => body`):**
   - Or-patterns MUST bind the exact same set of variable names with unifiable types across both alternatives, else `"E_OR_PAT_BINDINGS"`. Duplicate pattern variable within one alternative -> `"E_DUPLICATE_PAT_VAR"`.
   - Guards must check as `Bool`. **Crucial:** Guarded arms NEVER contribute to coverage in Maranget exhaustiveness or unreachability analysis!
9. **GADT-Aware Maranget Pattern Matrix Exhaustiveness & Unreachability:**
   - Built-in ADTs: `Option<T> = Some(T) | None`, `Result<T, E> = Ok(T) | Err(E)`, `Pair<A, B> = Pair(A, B)`.
   - Only **inhabited** (index-satisfiable) constructors of a GADT count toward completeness! Thus matching `Expr<Int>` with only `IntLit` and `Add` (when `If` is absent) or matching `Vec<Succ<n>, a>` with only `Cons(x, _)` IS **exhaustive** — and adding a trailing wildcard `_ => ...` after all inhabited constructors are covered MUST return `"E_UNREACHABLE_ARM"`.
   - Missing inhabited cases MUST return `"E_NON_EXHAUSTIVE"`. Redundant arms MUST return `"E_UNREACHABLE_ARM"`.
10. **Canonical Pretty-Printing:** `Int`, `Bool`, `Str`, `Unit`, `Ref<T>`, `Name<T1, T2>`, `a -> b`, `(a -> b) -> c`, `{ a: Int, b: Bool }`, `{ x: a | b }`, `forall a. a -> a`.

## Error Codes
`E_UNBOUND_VAR`, `E_TYPE_MISMATCH`, `E_INFINITE_TYPE`, `E_SKOLEM_ESCAPE`, `E_NON_EXHAUSTIVE`, `E_UNREACHABLE_ARM`, `E_OR_PAT_BINDINGS`, `E_UNKNOWN_CTOR`, `E_ARITY_MISMATCH`, `E_MISSING_FIELD`, `E_DUPLICATE_FIELD`, `E_DUPLICATE_BINDING`, `E_DUPLICATE_PAT_VAR`, `E_UNKNOWN_TYPE`, `E_PARSE`.

Do NOT modify `src/ast.ts` or `src/parser.ts`. No `any`. All 59 hidden tests must pass (strict 0/100 gate).
