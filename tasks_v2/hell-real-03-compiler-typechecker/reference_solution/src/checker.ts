import type { Expr, Pattern, TypeAnn, TypeDecl } from "./ast.ts";
import { ParseError, parseProgram } from "./parser.ts";

export type ErrorCode =
  | "E_UNBOUND_VAR" | "E_TYPE_MISMATCH" | "E_INFINITE_TYPE" | "E_SKOLEM_ESCAPE"
  | "E_NON_EXHAUSTIVE" | "E_UNREACHABLE_ARM" | "E_OR_PAT_BINDINGS" | "E_UNKNOWN_CTOR"
  | "E_ARITY_MISMATCH" | "E_MISSING_FIELD" | "E_DUPLICATE_FIELD" | "E_DUPLICATE_BINDING"
  | "E_DUPLICATE_PAT_VAR" | "E_UNKNOWN_TYPE" | "E_PARSE";

export type CheckResult = { ok: true; type: string } | { ok: false; code: ErrorCode; message: string };

class TypeErrorEx extends Error {
  readonly code: ErrorCode;
  constructor(code: ErrorCode, message: string) { super(message); this.code = code; }
}

class AbsurdGadtError extends Error {}

type TVar = { kind: "TVar"; id: number; level: number; link: Type | null; lacks: Set<string>; };
type TSkolem = { kind: "TSkolem"; id: number; name: string; level: number; };
type Type =
  | TVar | TSkolem
  | { kind: "TCon"; name: string; args: Type[] }
  | { kind: "TFun"; param: Type; ret: Type }
  | { kind: "TForall"; vars: number[]; body: Type }
  | { kind: "TRecord"; row: Type }
  | { kind: "TRowEmpty" }
  | { kind: "TRowExtend"; label: string; fieldType: Type; rest: Type };

interface CtorInfo {
  adtName: string;
  typeParams: string[];
  existentials: string[];
  paramAnns: TypeAnn[];
  returnArgs?: TypeAnn[];
}
interface AdtInfo { name: string; typeParams: string[]; ctors: Map<string, CtorInfo>; }
type PatHead = { kind: "Ctor"; name: string; arity: number } | { kind: "Bool"; value: boolean } | { kind: "Int"; value: number };

class Checker {
  private nextId = 1;
  private adts = new Map<string, AdtInfo>();
  private ctors = new Map<string, CtorInfo>();
  private eqSubst = new Map<number, Type>();

  constructor() {
    const builtins: TypeDecl[] = [
      { name: "Option", typeParams: ["T"], ctors: [{ name: "Some", existentials: [], params: [{ kind: "TName", name: "T", args: [] }] }, { name: "None", existentials: [], params: [] }] },
      { name: "Result", typeParams: ["T", "E"], ctors: [{ name: "Ok", existentials: [], params: [{ kind: "TName", name: "T", args: [] }] }, { name: "Err", existentials: [], params: [{ kind: "TName", name: "E", args: [] }] }] },
      { name: "Pair", typeParams: ["A", "B"], ctors: [{ name: "Pair", existentials: [], params: [{ kind: "TName", name: "A", args: [] }, { kind: "TName", name: "B", args: [] }] }] },
    ];
    for (const d of builtins) this.registerAdt(d);
  }

  registerAdt(decl: TypeDecl): void {
    const info: AdtInfo = { name: decl.name, typeParams: decl.typeParams, ctors: new Map() };
    this.adts.set(decl.name, info);
    for (const c of decl.ctors) {
      if (c.returnArgs && c.returnArgs.length !== decl.typeParams.length) {
        throw new TypeErrorEx("E_ARITY_MISMATCH", `GADT ctor '${c.name}' return arity mismatch`);
      }
      const ci: CtorInfo = {
        adtName: decl.name,
        typeParams: decl.typeParams,
        existentials: c.existentials ?? [],
        paramAnns: c.params,
        returnArgs: c.returnArgs,
      };
      info.ctors.set(c.name, ci);
      this.ctors.set(c.name, ci);
    }
  }

  private freshVar(level: number, lacks?: Set<string>): TVar {
    return { kind: "TVar", id: this.nextId++, level, link: null, lacks: new Set(lacks ?? []) };
  }
  private freshSkolem(name: string, level: number): TSkolem {
    return { kind: "TSkolem", id: this.nextId++, name, level };
  }

  private prune(t: Type): Type {
    if (t.kind === "TVar" && t.link !== null) {
      t.link = this.prune(t.link);
      return t.link;
    }
    if (t.kind === "TSkolem") {
      const rep = this.eqSubst.get(t.id);
      if (rep !== undefined) return this.prune(rep);
    }
    return t;
  }

  private pruneNoEq(t: Type): Type {
    if (t.kind === "TVar" && t.link !== null) return this.pruneNoEq(t.link);
    return t;
  }

  private checkOccursAndLevel(tv: TVar, t: Type): void {
    const p = this.prune(t);
    if (p.kind === "TVar") {
      if (p.id === tv.id) throw new TypeErrorEx("E_INFINITE_TYPE", "Occurs check failed");
      if (p.level > tv.level) p.level = tv.level;
      return;
    }
    if (p.kind === "TSkolem") {
      if (p.level > tv.level) throw new TypeErrorEx("E_SKOLEM_ESCAPE", `Skolem '${p.name}' escaped`);
      return;
    }
    if (p.kind === "TFun") { this.checkOccursAndLevel(tv, p.param); this.checkOccursAndLevel(tv, p.ret); }
    else if (p.kind === "TCon") { for (const a of p.args) this.checkOccursAndLevel(tv, a); }
    else if (p.kind === "TForall") { this.checkOccursAndLevel(tv, p.body); }
    else if (p.kind === "TRecord") { this.checkOccursAndLevel(tv, p.row); }
    else if (p.kind === "TRowExtend") { this.checkOccursAndLevel(tv, p.fieldType); this.checkOccursAndLevel(tv, p.rest); }
  }

  private skolemOccurs(skId: number, t: Type): boolean {
    const p = this.prune(t);
    if (p.kind === "TSkolem") return p.id === skId;
    if (p.kind === "TVar" || p.kind === "TRowEmpty") return false;
    if (p.kind === "TFun") return this.skolemOccurs(skId, p.param) || this.skolemOccurs(skId, p.ret);
    if (p.kind === "TCon") return p.args.some((a) => this.skolemOccurs(skId, a));
    if (p.kind === "TForall") return this.skolemOccurs(skId, p.body);
    if (p.kind === "TRecord") return this.skolemOccurs(skId, p.row);
    return this.skolemOccurs(skId, p.fieldType) || this.skolemOccurs(skId, p.rest);
  }

  private assertRowLacks(row: Type, forbidden: Set<string>): void {
    if (forbidden.size === 0) return;
    let cur = this.prune(row);
    while (cur.kind === "TRowExtend") {
      if (forbidden.has(cur.label)) throw new TypeErrorEx("E_DUPLICATE_FIELD", `Duplicate field '${cur.label}'`);
      cur = this.prune(cur.rest);
    }
    if (cur.kind === "TVar") { for (const l of forbidden) cur.lacks.add(l); }
  }

  private rewriteRow(row: Type, label: string, level: number, onMissingClosed: ErrorCode): { fieldType: Type; rest: Type } {
    const p = this.prune(row);
    if (p.kind === "TRowEmpty") throw new TypeErrorEx(onMissingClosed, `Missing field '${label}'`);
    if (p.kind === "TRowExtend") {
      if (p.label === label) return { fieldType: p.fieldType, rest: p.rest };
      const sub = this.rewriteRow(p.rest, label, level, onMissingClosed);
      return { fieldType: sub.fieldType, rest: { kind: "TRowExtend", label: p.label, fieldType: p.fieldType, rest: sub.rest } };
    }
    if (p.kind === "TVar") {
      if (p.lacks.has(label)) throw new TypeErrorEx("E_DUPLICATE_FIELD", `Forbidden duplicate field '${label}'`);
      const ft = this.freshVar(p.level);
      const nextLacks = new Set(p.lacks); nextLacks.add(label);
      const rest = this.freshVar(p.level, nextLacks);
      p.link = { kind: "TRowExtend", label, fieldType: ft, rest };
      return { fieldType: ft, rest };
    }
    throw new TypeErrorEx("E_TYPE_MISMATCH", "Expected row type");
  }

  private rowTailVar(row: Type): TVar | null {
    let cur = this.prune(row);
    while (cur.kind === "TRowExtend") cur = this.prune(cur.rest);
    return cur.kind === "TVar" ? cur : null;
  }

  private unify(a: Type, b: Type, level: number): void {
    const t1 = this.prune(a), t2 = this.prune(b);
    if (t1.kind === "TVar") {
      if (t2.kind === "TVar" && t1.id === t2.id) return;
      this.checkOccursAndLevel(t1, t2);
      this.assertRowLacks(t2, t1.lacks);
      if (t2.kind === "TVar") { for (const l of t1.lacks) t2.lacks.add(l); }
      t1.link = t2; return;
    }
    if (t2.kind === "TVar") {
      this.checkOccursAndLevel(t2, t1);
      this.assertRowLacks(t1, t2.lacks);
      t2.link = t1; return;
    }
    if (t1.kind === "TSkolem" && t2.kind === "TSkolem") {
      if (t1.id === t2.id) return;
      throw new TypeErrorEx("E_TYPE_MISMATCH", `Distinct skolems ${t1.name} vs ${t2.name}`);
    }
    if (t1.kind === "TFun" && t2.kind === "TFun") {
      this.unify(t1.param, t2.param, level); this.unify(t1.ret, t2.ret, level); return;
    }
    if (t1.kind === "TCon" && t2.kind === "TCon") {
      if (t1.name !== t2.name || t1.args.length !== t2.args.length) throw new TypeErrorEx("E_TYPE_MISMATCH", `Cannot unify ${t1.name} with ${t2.name}`);
      for (let i = 0; i < t1.args.length; i++) this.unify(t1.args[i], t2.args[i], level);
      return;
    }
    if (t1.kind === "TRecord" && t2.kind === "TRecord") { this.unify(t1.row, t2.row, level); return; }
    if (t1.kind === "TRowEmpty" && t2.kind === "TRowEmpty") return;
    if (t1.kind === "TRowExtend" && t2.kind === "TRowExtend") {
      const tail2Before = this.rowTailVar(t2);
      const { fieldType: ft2, rest: rest2 } = this.rewriteRow(t2, t1.label, level, "E_TYPE_MISMATCH");
      if (tail2Before !== null && this.rowTailVar(t1.rest)?.id === tail2Before.id) {
        throw new TypeErrorEx("E_INFINITE_TYPE", "Recursive row unification");
      }
      this.unify(t1.fieldType, ft2, level); this.unify(t1.rest, rest2, level); return;
    }
    if (t1.kind === "TForall" && t2.kind === "TForall") {
      this.subsume(t1, t2, level); this.subsume(t2, t1, level); return;
    }
    throw new TypeErrorEx("E_TYPE_MISMATCH", `Type mismatch: ${t1.kind} vs ${t2.kind}`);
  }

  // Unify GADT index arguments (scrutineeArg ~ ctorReturnArg) recording local skolem equalities into eqSubst.
  // Throws AbsurdGadtError if indices are unsatisfiable (e.g. Int ~ Bool or sk_a ~ Pair<sk_a, Int>).
  private unifyGadtEq(a: Type, b: Type, level: number, existSkIds: Set<number>): void {
    const t1 = this.prune(a), t2 = this.prune(b);
    if (t1.kind === "TSkolem" && t2.kind === "TSkolem" && t1.id === t2.id) return;
    // Prefer binding fresh pattern TVars (belonging to ctor's typeParams) to scrutinee types
    if (t2.kind === "TVar") {
      if (t1.kind === "TVar" && t1.id === t2.id) return;
      if (this.tvarOccurs(t2.id, t1)) throw new AbsurdGadtError("Occurs in GADT eq");
      t2.link = t1; return;
    }
    if (t1.kind === "TVar") {
      if (this.tvarOccurs(t1.id, t2)) throw new AbsurdGadtError("Occurs in GADT eq");
      this.checkOccursAndLevel(t1, t2);
      t1.link = t2; return;
    }
    // Local skolem equality refinement: if an outer skolem (not existential, or outer <= level) equates with t2
    if (t1.kind === "TSkolem") {
      if (this.skolemOccurs(t1.id, t2)) throw new AbsurdGadtError("Infinite GADT skolem eq");
      this.eqSubst.set(t1.id, t2);
      return;
    }
    if (t2.kind === "TSkolem") {
      if (this.skolemOccurs(t2.id, t1)) throw new AbsurdGadtError("Infinite GADT skolem eq");
      this.eqSubst.set(t2.id, t1);
      return;
    }
    if (t1.kind === "TCon" && t2.kind === "TCon") {
      if (t1.name !== t2.name || t1.args.length !== t2.args.length) {
        throw new AbsurdGadtError(`Absurd GADT index: ${t1.name} vs ${t2.name}`);
      }
      for (let i = 0; i < t1.args.length; i++) this.unifyGadtEq(t1.args[i], t2.args[i], level, existSkIds);
      return;
    }
    if (t1.kind === "TFun" && t2.kind === "TFun") {
      this.unifyGadtEq(t1.param, t2.param, level, existSkIds);
      this.unifyGadtEq(t1.ret, t2.ret, level, existSkIds);
      return;
    }
    if (t1.kind === "TRecord" && t2.kind === "TRecord") {
      try { this.unify(t1.row, t2.row, level); return; }
      catch { throw new AbsurdGadtError("Absurd GADT record index"); }
    }
    throw new AbsurdGadtError(`Absurd GADT index: ${t1.kind} vs ${t2.kind}`);
  }

  private tvarOccurs(tvId: number, t: Type): boolean {
    const p = this.prune(t);
    if (p.kind === "TVar") return p.id === tvId;
    if (p.kind === "TSkolem" || p.kind === "TRowEmpty") return false;
    if (p.kind === "TFun") return this.tvarOccurs(tvId, p.param) || this.tvarOccurs(tvId, p.ret);
    if (p.kind === "TCon") return p.args.some((a) => this.tvarOccurs(tvId, a));
    if (p.kind === "TForall") return this.tvarOccurs(tvId, p.body);
    if (p.kind === "TRecord") return this.tvarOccurs(tvId, p.row);
    return this.tvarOccurs(tvId, p.fieldType) || this.tvarOccurs(tvId, p.rest);
  }

  // Pure non-mutating check: is constructor `ci` inhabited for scrutinee type `scrut`?
  private isCtorInhabited(ci: CtorInfo, scrut: Type): boolean {
    const ps = this.prune(scrut);
    if (ps.kind !== "TCon") return true;
    if (ps.name !== ci.adtName) return false;
    if (!ci.returnArgs) return true;
    // Build fresh isolated vars for ci.typeParams & ci.existentials
    const scope = new Map<string, Type>();
    for (const tp of ci.typeParams) scope.set(tp, this.freshVar(9999));
    for (const ex of ci.existentials) scope.set(ex, this.freshVar(9999));
    const retArgs = ci.returnArgs.map((a) => this.resolveAnn(a, scope, 9999));

    const localLinks = new Map<number, Type>();
    const localSk = new Map<number, Type>();
    const pSpec = (t: Type): Type => {
      if (t.kind === "TVar") {
        if (localLinks.has(t.id)) return pSpec(localLinks.get(t.id)!);
        if (t.link !== null) return pSpec(t.link);
        return t;
      }
      if (t.kind === "TSkolem") {
        if (localSk.has(t.id)) return pSpec(localSk.get(t.id)!);
        if (this.eqSubst.has(t.id)) return pSpec(this.eqSubst.get(t.id)!);
        return t;
      }
      return t;
    };
    const occSpec = (kind: "TVar" | "TSkolem", id: number, t: Type): boolean => {
      const p = pSpec(t);
      if (p.kind === kind && p.id === id) return true;
      if (p.kind === "TVar" || p.kind === "TSkolem" || p.kind === "TRowEmpty") return false;
      if (p.kind === "TFun") return occSpec(kind, id, p.param) || occSpec(kind, id, p.ret);
      if (p.kind === "TCon") return p.args.some((a) => occSpec(kind, id, a));
      if (p.kind === "TForall") return occSpec(kind, id, p.body);
      if (p.kind === "TRecord") return occSpec(kind, id, p.row);
      return occSpec(kind, id, p.fieldType) || occSpec(kind, id, p.rest);
    };
    const uniSpec = (a: Type, b: Type): boolean => {
      const t1 = pSpec(a), t2 = pSpec(b);
      if (t1.kind === "TVar" && t2.kind === "TVar" && t1.id === t2.id) return true;
      if (t1.kind === "TSkolem" && t2.kind === "TSkolem" && t1.id === t2.id) return true;
      if (t2.kind === "TVar") {
        if (occSpec("TVar", t2.id, t1)) return false;
        localLinks.set(t2.id, t1); return true;
      }
      if (t1.kind === "TVar") {
        if (occSpec("TVar", t1.id, t2)) return false;
        localLinks.set(t1.id, t2); return true;
      }
      if (t1.kind === "TSkolem") {
        if (occSpec("TSkolem", t1.id, t2)) return false;
        localSk.set(t1.id, t2); return true;
      }
      if (t2.kind === "TSkolem") {
        if (occSpec("TSkolem", t2.id, t1)) return false;
        localSk.set(t2.id, t1); return true;
      }
      if (t1.kind === "TCon" && t2.kind === "TCon") {
        if (t1.name !== t2.name || t1.args.length !== t2.args.length) return false;
        for (let i = 0; i < t1.args.length; i++) if (!uniSpec(t1.args[i], t2.args[i])) return false;
        return true;
      }
      if (t1.kind === "TFun" && t2.kind === "TFun") {
        return uniSpec(t1.param, t2.param) && uniSpec(t1.ret, t2.ret);
      }
      if (t1.kind === "TRowEmpty" && t2.kind === "TRowEmpty") return true;
      if (t1.kind === "TRecord" && t2.kind === "TRecord") return true;
      return false;
    };
    for (let i = 0; i < ps.args.length; i++) {
      if (!uniSpec(ps.args[i], retArgs[i])) return false;
    }
    return true;
  }

  private containsSkolem(t: Type, skIds: Set<number>, useEq = false): boolean {
    const p = useEq ? this.prune(t) : this.pruneNoEq(t);
    if (p.kind === "TSkolem") return skIds.has(p.id);
    if (p.kind === "TVar" || p.kind === "TRowEmpty") return false;
    if (p.kind === "TFun") return this.containsSkolem(p.param, skIds, useEq) || this.containsSkolem(p.ret, skIds, useEq);
    if (p.kind === "TCon") return p.args.some((a) => this.containsSkolem(a, skIds, useEq));
    if (p.kind === "TForall") return this.containsSkolem(p.body, skIds, useEq);
    if (p.kind === "TRecord") return this.containsSkolem(p.row, skIds, useEq);
    return this.containsSkolem(p.fieldType, skIds, useEq) || this.containsSkolem(p.rest, skIds, useEq);
  }

  private substQuant(t: Type, map: Map<number, Type>): Type {
    const p = this.prune(t);
    if (p.kind === "TVar") return map.get(p.id) ?? p;
    if (p.kind === "TSkolem" || p.kind === "TRowEmpty") return p;
    if (p.kind === "TFun") return { kind: "TFun", param: this.substQuant(p.param, map), ret: this.substQuant(p.ret, map) };
    if (p.kind === "TCon") return { kind: "TCon", name: p.name, args: p.args.map((a) => this.substQuant(a, map)) };
    if (p.kind === "TForall") {
      const f = new Map(map); for (const v of p.vars) f.delete(v);
      return { kind: "TForall", vars: p.vars, body: this.substQuant(p.body, f) };
    }
    if (p.kind === "TRecord") return { kind: "TRecord", row: this.substQuant(p.row, map) };
    return { kind: "TRowExtend", label: p.label, fieldType: this.substQuant(p.fieldType, map), rest: this.substQuant(p.rest, map) };
  }

  private collectLacks(t: Type, out: Map<number, Set<string>>): void {
    const p = this.prune(t);
    if (p.kind === "TVar") { if (p.lacks.size > 0) out.set(p.id, p.lacks); }
    else if (p.kind === "TFun") { this.collectLacks(p.param, out); this.collectLacks(p.ret, out); }
    else if (p.kind === "TCon") { for (const a of p.args) this.collectLacks(a, out); }
    else if (p.kind === "TForall") { this.collectLacks(p.body, out); }
    else if (p.kind === "TRecord") { this.collectLacks(p.row, out); }
    else if (p.kind === "TRowExtend") { this.collectLacks(p.fieldType, out); this.collectLacks(p.rest, out); }
  }

  private instantiateForall(t: Type, level: number): Type {
    let cur = this.prune(t);
    while (cur.kind === "TForall") {
      const lacksMap = new Map<number, Set<string>>();
      this.collectLacks(cur.body, lacksMap);
      const m = new Map<number, Type>();
      for (const vid of cur.vars) m.set(vid, this.freshVar(level, lacksMap.get(vid)));
      cur = this.prune(this.substQuant(cur.body, m));
    }
    return cur;
  }

  private subsume(actual: Type, expected: Type, level: number, env?: Map<string, Type>): void {
    const exp = this.prune(expected), act = this.prune(actual);
    if (exp.kind === "TForall") {
      const skLevel = level + 1;
      const m = new Map<number, Type>(); const skIds = new Set<number>();
      for (const vid of exp.vars) { const sk = this.freshSkolem(`s${vid}`, skLevel); m.set(vid, sk); skIds.add(sk.id); }
      this.subsume(act, this.substQuant(exp.body, m), skLevel, env);
      if (this.containsSkolem(act, skIds)) throw new TypeErrorEx("E_SKOLEM_ESCAPE", "Skolem escaped");
      if (env) { for (const et of env.values()) if (this.containsSkolem(et, skIds)) throw new TypeErrorEx("E_SKOLEM_ESCAPE", "Skolem escaped into env"); }
      return;
    }
    if (act.kind === "TForall") { this.subsume(this.instantiateForall(act, level), exp, level, env); return; }
    if (act.kind === "TFun" && exp.kind === "TFun") {
      this.subsume(exp.param, act.param, level, env);
      this.subsume(act.ret, exp.ret, level, env);
      return;
    }
    this.unify(act, exp, level);
  }

  private resolveAnn(ann: TypeAnn, scope: Map<string, Type>, level: number): Type {
    if (ann.kind === "TForall") {
      const innerScope = new Map(scope); const qvars: number[] = [];
      for (const vn of ann.vars) { const tv = this.freshVar(level + 1); qvars.push(tv.id); innerScope.set(vn, tv); }
      return { kind: "TForall", vars: qvars, body: this.resolveAnn(ann.body, innerScope, level + 1) };
    }
    if (ann.kind === "TFun") return { kind: "TFun", param: this.resolveAnn(ann.param, scope, level), ret: this.resolveAnn(ann.ret, scope, level) };
    if (ann.kind === "TRecord") {
      const seen = new Set<string>();
      for (const f of ann.fields) { if (seen.has(f.name)) throw new TypeErrorEx("E_DUPLICATE_FIELD", `Duplicate field '${f.name}'`); seen.add(f.name); }
      let row: Type = { kind: "TRowEmpty" };
      if (ann.tail) {
        let tv = scope.get(ann.tail);
        if (!tv) { tv = this.freshVar(level, seen); scope.set(ann.tail, tv); }
        else if (tv.kind === "TVar") { for (const l of seen) tv.lacks.add(l); }
        row = tv;
      }
      for (let i = ann.fields.length - 1; i >= 0; i--) {
        const f = ann.fields[i];
        row = { kind: "TRowExtend", label: f.name, fieldType: this.resolveAnn(f.type, scope, level), rest: row };
      }
      return { kind: "TRecord", row };
    }
    if (scope.has(ann.name)) {
      if (ann.args.length > 0) throw new TypeErrorEx("E_ARITY_MISMATCH", `Type var '${ann.name}' takes 0 args`);
      return scope.get(ann.name)!;
    }
    if (["Int", "Bool", "Str", "Unit"].includes(ann.name)) {
      if (ann.args.length !== 0) throw new TypeErrorEx("E_ARITY_MISMATCH", `${ann.name} takes 0 args`);
      return { kind: "TCon", name: ann.name, args: [] };
    }
    if (ann.name === "Ref") {
      if (ann.args.length !== 1) throw new TypeErrorEx("E_ARITY_MISMATCH", "Ref takes 1 arg");
      return { kind: "TCon", name: "Ref", args: [this.resolveAnn(ann.args[0], scope, level)] };
    }
    if (ann.name[0] >= "a" && ann.name[0] <= "z" && ann.args.length === 0) {
      const tv = this.freshVar(level); scope.set(ann.name, tv); return tv;
    }
    const adt = this.adts.get(ann.name);
    if (!adt) throw new TypeErrorEx("E_UNKNOWN_TYPE", `Unknown type '${ann.name}'`);
    if (ann.args.length !== adt.typeParams.length) throw new TypeErrorEx("E_ARITY_MISMATCH", `Type '${ann.name}' arity mismatch`);
    return { kind: "TCon", name: adt.name, args: ann.args.map((a) => this.resolveAnn(a, scope, level)) };
  }

  private instantiateCtorForConstruct(name: string, level: number): { paramTypes: Type[]; resultType: Type } {
    const ci = this.ctors.get(name);
    if (!ci) throw new TypeErrorEx("E_UNKNOWN_CTOR", `Unknown ctor '${name}'`);
    const scope = new Map<string, Type>();
    const argVars: Type[] = [];
    for (const tp of ci.typeParams) { const v = this.freshVar(level); scope.set(tp, v); argVars.push(v); }
    for (const ex of ci.existentials) { scope.set(ex, this.freshVar(level)); }
    const paramTypes = ci.paramAnns.map((a) => this.resolveAnn(a, scope, level));
    const retArgs = ci.returnArgs ? ci.returnArgs.map((a) => this.resolveAnn(a, scope, level)) : argVars;
    return { paramTypes, resultType: { kind: "TCon", name: ci.adtName, args: retArgs } };
  }

  private instantiateCtorForPattern(name: string, level: number): {
    ci: CtorInfo;
    paramTypes: Type[];
    resultType: Type;
    existSkIds: Set<number>;
  } {
    const ci = this.ctors.get(name);
    if (!ci) throw new TypeErrorEx("E_UNKNOWN_CTOR", `Unknown ctor '${name}'`);
    const scope = new Map<string, Type>();
    const argVars: Type[] = [];
    const existSkIds = new Set<number>();
    for (const tp of ci.typeParams) { const v = this.freshVar(level); scope.set(tp, v); argVars.push(v); }
    for (const ex of ci.existentials) {
      const sk = this.freshSkolem(`ex_${ex}`, level);
      scope.set(ex, sk);
      existSkIds.add(sk.id);
    }
    const paramTypes = ci.paramAnns.map((a) => this.resolveAnn(a, scope, level));
    const retArgs = ci.returnArgs ? ci.returnArgs.map((a) => this.resolveAnn(a, scope, level)) : argVars;
    return { ci, paramTypes, resultType: { kind: "TCon", name: ci.adtName, args: retArgs }, existSkIds };
  }

  private isSyntacticValue(e: Expr): boolean {
    switch (e.kind) {
      case "EInt": case "EBool": case "EStr": case "EUnit": case "EVar": case "ELam": return true;
      case "ECtor": return e.args.every((a) => this.isSyntacticValue(a));
      case "ERecord": return e.fields.every((f) => this.isSyntacticValue(f.value));
      case "ERecExtend": return this.isSyntacticValue(e.base) && this.isSyntacticValue(e.value);
      case "ERecRestrict": return this.isSyntacticValue(e.base);
      case "EAnn": return this.isSyntacticValue(e.expr);
      default: return false;
    }
  }

  private generalize(t: Type, level: number): Type {
    const q: number[] = []; const seen = new Set<number>();
    const collect = (ty: Type) => {
      const p = this.prune(ty);
      if (p.kind === "TVar") { if (p.level > level && !seen.has(p.id)) { seen.add(p.id); q.push(p.id); } }
      else if (p.kind === "TFun") { collect(p.param); collect(p.ret); }
      else if (p.kind === "TCon") { for (const a of p.args) collect(a); }
      else if (p.kind === "TForall") { for (const v of p.vars) seen.add(v); collect(p.body); }
      else if (p.kind === "TRecord") collect(p.row);
      else if (p.kind === "TRowExtend") { collect(p.fieldType); collect(p.rest); }
    };
    collect(t);
    return q.length === 0 ? t : { kind: "TForall", vars: q, body: t };
  }

  private clampLevels(t: Type, maxLevel: number): void {
    const p = this.prune(t);
    if (p.kind === "TVar") { if (p.level > maxLevel) p.level = maxLevel; }
    else if (p.kind === "TFun") { this.clampLevels(p.param, maxLevel); this.clampLevels(p.ret, maxLevel); }
    else if (p.kind === "TCon") { for (const a of p.args) this.clampLevels(a, maxLevel); }
    else if (p.kind === "TForall") this.clampLevels(p.body, maxLevel);
    else if (p.kind === "TRecord") this.clampLevels(p.row, maxLevel);
    else if (p.kind === "TRowExtend") { this.clampLevels(p.fieldType, maxLevel); this.clampLevels(p.rest, maxLevel); }
  }

  private inferPattern(pat: Pattern, expected: Type, level: number, existSkIds: Set<number>): Map<string, Type> {
    if (pat.kind === "POr") {
      const savedEq = new Map(this.eqSubst);
      const lb = this.inferPattern(pat.left, expected, level, existSkIds);
      this.eqSubst = new Map(savedEq);
      const rb = this.inferPattern(pat.right, expected, level, existSkIds);
      if (lb.size !== rb.size) throw new TypeErrorEx("E_OR_PAT_BINDINGS", "Or-pattern bindings mismatch");
      for (const [k, lt] of lb.entries()) {
        const rt = rb.get(k);
        if (!rt) throw new TypeErrorEx("E_OR_PAT_BINDINGS", `Or-pattern var '${k}' missing`);
        this.unify(lt, rt, level);
      }
      this.eqSubst = savedEq;
      return lb;
    }
    const bindings = new Map<string, Type>();
    const walk = (p: Pattern, exp: Type) => {
      switch (p.kind) {
        case "PWild": return;
        case "PVar":
          if (bindings.has(p.name)) throw new TypeErrorEx("E_DUPLICATE_PAT_VAR", `Dup var '${p.name}'`);
          bindings.set(p.name, exp); return;
        case "PBool": this.unify(exp, { kind: "TCon", name: "Bool", args: [] }, level); return;
        case "PInt": this.unify(exp, { kind: "TCon", name: "Int", args: [] }, level); return;
        case "PCtor": {
          const { ci, paramTypes, resultType, existSkIds: cSk } = this.instantiateCtorForPattern(p.name, level);
          for (const id of cSk) existSkIds.add(id);
          if (p.args.length !== paramTypes.length) throw new TypeErrorEx("E_ARITY_MISMATCH", "Ctor arity mismatch");
          const pe = this.prune(exp);
          if (ci.returnArgs || ci.existentials.length > 0) {
            if (pe.kind === "TCon") {
              if (pe.name !== ci.adtName) {
                throw new TypeErrorEx("E_TYPE_MISMATCH", `Cannot match ${ci.adtName} ctor '${p.name}' against ${pe.name}`);
              }
              const rCon = resultType as { kind: "TCon"; name: string; args: Type[] };
              for (let i = 0; i < pe.args.length; i++) {
                this.unifyGadtEq(pe.args[i], rCon.args[i], level, existSkIds);
              }
            } else {
              this.unify(exp, resultType, level);
            }
          } else {
            this.unify(exp, resultType, level);
          }
          for (let i = 0; i < p.args.length; i++) {
            const sub = this.inferPattern(p.args[i], paramTypes[i], level, existSkIds);
            for (const [k, vt] of sub.entries()) {
              if (bindings.has(k)) throw new TypeErrorEx("E_DUPLICATE_PAT_VAR", `Dup var '${k}'`);
              bindings.set(k, vt);
            }
          }
          return;
        }
        case "POr": {
          const sub = this.inferPattern(p, exp, level, existSkIds);
          for (const [k, vt] of sub.entries()) {
            if (bindings.has(k)) throw new TypeErrorEx("E_DUPLICATE_PAT_VAR", `Dup var '${k}'`);
            bindings.set(k, vt);
          }
          return;
        }
      }
    };
    walk(pat, expected);
    return bindings;
  }

  private expandOr(p: Pattern): Pattern[] {
    if (p.kind === "POr") return [...this.expandOr(p.left), ...this.expandOr(p.right)];
    if (p.kind === "PCtor") {
      let combos: Pattern[][] = [[]];
      for (const a of p.args) {
        const alts = this.expandOr(a);
        const next: Pattern[][] = [];
        for (const c of combos) for (const alt of alts) next.push([...c, alt]);
        combos = next;
      }
      return combos.map((args) => ({ kind: "PCtor", name: p.name, args }));
    }
    return [p];
  }

  private patHead(p: Pattern): PatHead | null {
    if (p.kind === "PCtor") return { kind: "Ctor", name: p.name, arity: p.args.length };
    if (p.kind === "PBool") return { kind: "Bool", value: p.value };
    if (p.kind === "PInt") return { kind: "Int", value: p.value };
    return null;
  }
  private headKey(h: PatHead): string { return h.kind === "Ctor" ? `C:${h.name}` : h.kind === "Bool" ? `B:${h.value}` : `I:${h.value}`; }
  private headSubPatterns(p: Pattern, h: PatHead): Pattern[] | null {
    if (p.kind === "PWild" || p.kind === "PVar") return Array.from({ length: h.kind === "Ctor" ? h.arity : 0 }, () => ({ kind: "PWild" as const }));
    const ph = this.patHead(p);
    if (!ph || this.headKey(ph) !== this.headKey(h)) return null;
    return p.kind === "PCtor" ? p.args : [];
  }
  private specializeRow(row: Pattern[], h: PatHead): Pattern[] | null {
    const subs = this.headSubPatterns(row[0], h);
    return subs === null ? null : [...subs, ...row.slice(1)];
  }
  private specializeMatrix(matrix: Pattern[][], h: PatHead): Pattern[][] {
    const out: Pattern[][] = [];
    for (const r of matrix) { const sr = this.specializeRow(r, h); if (sr !== null) out.push(sr); }
    return out;
  }
  private defaultMatrix(matrix: Pattern[][]): Pattern[][] {
    const out: Pattern[][] = [];
    for (const r of matrix) if (r[0].kind === "PWild" || r[0].kind === "PVar") out.push(r.slice(1));
    return out;
  }

  private completeConstructorsForType(t: Type): PatHead[] | null {
    const p = this.prune(t);
    if (p.kind !== "TCon") return null;
    if (p.name === "Bool") return [{ kind: "Bool", value: true }, { kind: "Bool", value: false }];
    const adt = this.adts.get(p.name);
    if (!adt) return null;
    const out: PatHead[] = [];
    for (const [cname, ci] of adt.ctors.entries()) {
      if (this.isCtorInhabited(ci, p)) {
        out.push({ kind: "Ctor", name: cname, arity: ci.paramAnns.length });
      }
    }
    return out;
  }

  private subTypesForHead(t: Type, h: PatHead): Type[] {
    if (h.kind !== "Ctor") return [];
    const p = this.prune(t);
    const ci = this.ctors.get(h.name)!;
    const scope = new Map<string, Type>();
    if (!ci.returnArgs && ci.existentials.length === 0) {
      if (p.kind === "TCon") { for (let i = 0; i < ci.typeParams.length; i++) scope.set(ci.typeParams[i], p.args[i] ?? this.freshVar(0)); }
      else { for (const tp of ci.typeParams) scope.set(tp, this.freshVar(0)); }
      return ci.paramAnns.map((a) => this.resolveAnn(a, scope, 0));
    }
    // GADT ctor: instantiate fresh vars & refine against p.args without polluting outer eqSubst
    for (const tp of ci.typeParams) scope.set(tp, this.freshVar(9999));
    for (const ex of ci.existentials) scope.set(ex, this.freshSkolem(`m_${ex}`, 9999));
    const paramTypes = ci.paramAnns.map((a) => this.resolveAnn(a, scope, 9999));
    const retArgs = ci.returnArgs ? ci.returnArgs.map((a) => this.resolveAnn(a, scope, 9999)) : ci.typeParams.map((tp) => scope.get(tp)!);
    if (p.kind === "TCon" && p.name === ci.adtName) {
      const savedEq = new Map(this.eqSubst);
      try {
        for (let i = 0; i < p.args.length; i++) {
          this.unifyGadtEq(p.args[i], retArgs[i], 9999, new Set());
        }
        return paramTypes.map((pt) => this.deepResolve(pt));
      } catch {
        return paramTypes;
      } finally {
        this.eqSubst = savedEq;
      }
    }
    return paramTypes;
  }

  private deepResolve(t: Type): Type {
    const p = this.prune(t);
    if (p.kind === "TCon") return { kind: "TCon", name: p.name, args: p.args.map((a) => this.deepResolve(a)) };
    if (p.kind === "TFun") return { kind: "TFun", param: this.deepResolve(p.param), ret: this.deepResolve(p.ret) };
    if (p.kind === "TRecord") return { kind: "TRecord", row: this.deepResolve(p.row) };
    if (p.kind === "TRowExtend") return { kind: "TRowExtend", label: p.label, fieldType: this.deepResolve(p.fieldType), rest: this.deepResolve(p.rest) };
    return p;
  }

  private isUseful(matrix: Pattern[][], row: Pattern[], colTypes: Type[]): boolean {
    if (row.length === 0) return matrix.length === 0;
    const head = this.patHead(row[0]);
    if (head !== null) {
      if (head.kind === "Ctor") {
        const ci = this.ctors.get(head.name);
        if (ci && !this.isCtorInhabited(ci, colTypes[0])) return false;
      }
      if (matrix.length === 0) {
        const subTypes = this.subTypesForHead(colTypes[0], head);
        return this.isUseful([], this.specializeRow(row, head)!, [...subTypes, ...colTypes.slice(1)]);
      }
      const subTypes = this.subTypesForHead(colTypes[0], head);
      return this.isUseful(this.specializeMatrix(matrix, head), this.specializeRow(row, head)!, [...subTypes, ...colTypes.slice(1)]);
    }
    const fullSig = this.completeConstructorsForType(colTypes[0]);
    if (fullSig !== null && fullSig.length === 0) {
      // Uninhabited type (e.g. EqT<Int, Bool>) -> wildcard is unreachable / empty match is exhaustive!
      return false;
    }
    if (matrix.length === 0) return true;
    const present = new Map<string, PatHead>();
    for (const r of matrix) { const h = this.patHead(r[0]); if (h !== null) present.set(this.headKey(h), h); }
    const isComplete = fullSig !== null && fullSig.length > 0 && fullSig.every((h) => present.has(this.headKey(h)));
    if (isComplete && fullSig !== null) {
      for (const h of fullSig) {
        const subTypes = this.subTypesForHead(colTypes[0], h);
        if (this.isUseful(this.specializeMatrix(matrix, h), this.specializeRow(row, h)!, [...subTypes, ...colTypes.slice(1)])) return true;
      }
      return false;
    }
    return this.isUseful(this.defaultMatrix(matrix), row.slice(1), colTypes.slice(1));
  }

  private checkMatch(e: Extract<Expr, { kind: "EMatch" }>, expectedOpt: Type | null, env: Map<string, Type>, level: number): Type {
    const st = this.infer(e.scrutinee, env, level);
    const resTy = expectedOpt ?? this.freshVar(level);
    const branchLevel = level + 1;

    for (const arm of e.arms) {
      const savedEq = new Map(this.eqSubst);
      const existSkIds = new Set<number>();
      let pBinds: Map<string, Type>;
      try {
        pBinds = this.inferPattern(arm.pattern, st, branchLevel, existSkIds);
      } catch (err) {
        this.eqSubst = savedEq;
        if (err instanceof AbsurdGadtError) {
          throw new TypeErrorEx("E_UNREACHABLE_ARM", err.message);
        }
        throw err;
      }
      try {
        const armEnv = new Map(env);
        for (const [k, vt] of pBinds.entries()) armEnv.set(k, vt);
        if (arm.guard) this.check(arm.guard, { kind: "TCon", name: "Bool", args: [] }, armEnv, branchLevel);
        if (expectedOpt !== null) {
          this.check(arm.body, resTy, armEnv, branchLevel);
        } else {
          const bt = this.infer(arm.body, armEnv, branchLevel);
          this.unify(resTy, bt, level);
        }
      } finally {
        this.eqSubst = savedEq;
      }
      if (existSkIds.size > 0) {
        if (this.containsSkolem(resTy, existSkIds, false)) {
          throw new TypeErrorEx("E_SKOLEM_ESCAPE", "Existential type variable escaped match branch");
        }
        for (const et of env.values()) {
          if (this.containsSkolem(et, existSkIds, false)) {
            throw new TypeErrorEx("E_SKOLEM_ESCAPE", "Existential type variable escaped into outer env");
          }
        }
      }
    }

    const finalSt = this.prune(st);
    const matrix: Pattern[][] = [];
    for (const arm of e.arms) {
      const alts = this.expandOr(arm.pattern);
      let anyUseful = false;
      for (const alt of alts) { if (this.isUseful(matrix, [alt], [finalSt])) { anyUseful = true; break; } }
      if (!anyUseful) throw new TypeErrorEx("E_UNREACHABLE_ARM", "Unreachable arm");
      if (!arm.guard) { for (const alt of alts) matrix.push([alt]); }
    }
    if (this.isUseful(matrix, [{ kind: "PWild" }], [finalSt])) throw new TypeErrorEx("E_NON_EXHAUSTIVE", "Non-exhaustive match");
    return this.prune(resTy);
  }

  check(e: Expr, expected: Type, env: Map<string, Type>, level: number): void {
    const exp = this.prune(expected);
    if (exp.kind === "TForall") {
      const skLevel = level + 1;
      const m = new Map<number, Type>(); const skIds = new Set<number>();
      for (const vid of exp.vars) { const sk = this.freshSkolem(`s${vid}`, skLevel); m.set(vid, sk); skIds.add(sk.id); }
      this.check(e, this.substQuant(exp.body, m), env, skLevel);
      for (const et of env.values()) if (this.containsSkolem(et, skIds)) throw new TypeErrorEx("E_SKOLEM_ESCAPE", "Skolem escaped into env");
      return;
    }
    if (e.kind === "ELam" && exp.kind === "TFun") {
      if (e.paramAnn) {
        const annT = this.resolveAnn(e.paramAnn, new Map(), level);
        this.subsume(exp.param, annT, level, env);
        const nextEnv = new Map(env); nextEnv.set(e.param, annT);
        this.check(e.body, exp.ret, nextEnv, level);
      } else {
        const nextEnv = new Map(env); nextEnv.set(e.param, exp.param);
        this.check(e.body, exp.ret, nextEnv, level);
      }
      return;
    }
    if (e.kind === "EMatch") {
      this.checkMatch(e, expected, env, level);
      return;
    }
    if (e.kind === "EIf") {
      this.check(e.cond, { kind: "TCon", name: "Bool", args: [] }, env, level);
      this.check(e.thenBranch, expected, env, level);
      this.check(e.elseBranch, expected, env, level);
      return;
    }
    if (e.kind === "ELet") {
      const bound = this.bindLet(e, env, level);
      const nextEnv = new Map(env); nextEnv.set(e.name, bound);
      this.check(e.body, expected, nextEnv, level);
      return;
    }
    if (e.kind === "ELetRec") {
      const bodyEnv = this.bindLetRec(e, env, level);
      this.check(e.body, expected, bodyEnv, level);
      return;
    }
    const inferred = this.infer(e, env, level);
    this.subsume(inferred, exp, level, env);
  }

  private bindLet(e: Extract<Expr, { kind: "ELet" }>, env: Map<string, Type>, level: number): Type {
    if (e.ann) {
      const annT = this.resolveAnn(e.ann, new Map(), level);
      this.check(e.value, annT, env, level);
      return annT;
    }
    const vt = this.infer(e.value, env, level + 1);
    if (this.isSyntacticValue(e.value)) return this.generalize(vt, level);
    this.clampLevels(vt, level);
    return vt;
  }

  private bindLetRec(e: Extract<Expr, { kind: "ELetRec" }>, env: Map<string, Type>, level: number): Map<string, Type> {
    const seen = new Set<string>();
    const recEnv = new Map(env);
    const ps: Array<{ name: string; ann?: Type; tv: Type; expr: Expr }> = [];
    for (const b of e.bindings) {
      if (seen.has(b.name)) throw new TypeErrorEx("E_DUPLICATE_BINDING", `Dup rec '${b.name}'`);
      seen.add(b.name);
      if (b.ann) {
        const annT = this.resolveAnn(b.ann, new Map(), level);
        recEnv.set(b.name, annT);
        ps.push({ name: b.name, ann: annT, tv: annT, expr: b.value });
      } else {
        const tv = this.freshVar(level + 1);
        recEnv.set(b.name, tv);
        ps.push({ name: b.name, tv, expr: b.value });
      }
    }
    for (const p of ps) {
      if (p.ann) {
        this.check(p.expr, p.ann, recEnv, level);
      } else {
        this.unify(p.tv, this.infer(p.expr, recEnv, level + 1), level + 1);
      }
    }
    const bodyEnv = new Map(env);
    for (const p of ps) {
      if (p.ann) bodyEnv.set(p.name, p.ann);
      else if (this.isSyntacticValue(p.expr)) bodyEnv.set(p.name, this.generalize(p.tv, level));
      else { this.clampLevels(p.tv, level); bodyEnv.set(p.name, p.tv); }
    }
    return bodyEnv;
  }

  infer(e: Expr, env: Map<string, Type>, level: number): Type {
    switch (e.kind) {
      case "EInt": return { kind: "TCon", name: "Int", args: [] };
      case "EBool": return { kind: "TCon", name: "Bool", args: [] };
      case "EStr": return { kind: "TCon", name: "Str", args: [] };
      case "EUnit": return { kind: "TCon", name: "Unit", args: [] };
      case "EVar": {
        const t = env.get(e.name);
        if (!t) throw new TypeErrorEx("E_UNBOUND_VAR", `Unbound '${e.name}'`);
        return this.instantiateForall(t, level);
      }
      case "ECtor": {
        const { paramTypes, resultType } = this.instantiateCtorForConstruct(e.name, level);
        if (e.args.length !== paramTypes.length) throw new TypeErrorEx("E_ARITY_MISMATCH", "Ctor arity");
        for (let i = 0; i < e.args.length; i++) this.check(e.args[i], paramTypes[i], env, level);
        return this.prune(resultType);
      }
      case "ELam": {
        const pt = e.paramAnn ? this.resolveAnn(e.paramAnn, new Map(), level) : this.freshVar(level);
        const nextEnv = new Map(env); nextEnv.set(e.param, pt);
        return { kind: "TFun", param: pt, ret: this.infer(e.body, nextEnv, level) };
      }
      case "EApp": {
        const pft = this.prune(this.instantiateForall(this.infer(e.fn, env, level), level));
        if (pft.kind === "TFun") { this.check(e.arg, pft.param, env, level); return this.prune(pft.ret); }
        const at = this.infer(e.arg, env, level);
        const rt = this.freshVar(level);
        this.unify(pft, { kind: "TFun", param: at, ret: rt }, level);
        return this.prune(rt);
      }
      case "ELet": {
        const bound = this.bindLet(e, env, level);
        const nextEnv = new Map(env); nextEnv.set(e.name, bound);
        return this.infer(e.body, nextEnv, level);
      }
      case "ELetRec": {
        const bodyEnv = this.bindLetRec(e, env, level);
        return this.infer(e.body, bodyEnv, level);
      }
      case "EIf": {
        this.check(e.cond, { kind: "TCon", name: "Bool", args: [] }, env, level);
        const t1 = this.infer(e.thenBranch, env, level), t2 = this.infer(e.elseBranch, env, level);
        this.unify(t1, t2, level); return this.prune(t1);
      }
      case "EUnary": {
        const expect: Type = { kind: "TCon", name: e.op === "!" ? "Bool" : "Int", args: [] };
        this.unify(this.infer(e.expr, env, level), expect, level); return expect;
      }
      case "EBin": {
        const lt = this.infer(e.left, env, level), rt = this.infer(e.right, env, level);
        if (["+", "-", "*"].includes(e.op)) {
          this.unify(lt, { kind: "TCon", name: "Int", args: [] }, level);
          this.unify(rt, { kind: "TCon", name: "Int", args: [] }, level);
          return { kind: "TCon", name: "Int", args: [] };
        }
        if (["<", "<=", ">", ">="].includes(e.op)) {
          this.unify(lt, { kind: "TCon", name: "Int", args: [] }, level);
          this.unify(rt, { kind: "TCon", name: "Int", args: [] }, level);
          return { kind: "TCon", name: "Bool", args: [] };
        }
        if (["&&", "||"].includes(e.op)) {
          this.unify(lt, { kind: "TCon", name: "Bool", args: [] }, level);
          this.unify(rt, { kind: "TCon", name: "Bool", args: [] }, level);
          return { kind: "TCon", name: "Bool", args: [] };
        }
        this.unify(lt, rt, level); return { kind: "TCon", name: "Bool", args: [] };
      }
      case "ERecord": {
        const seen = new Set<string>(); let row: Type = { kind: "TRowEmpty" };
        for (let i = e.fields.length - 1; i >= 0; i--) {
          const f = e.fields[i];
          if (seen.has(f.name)) throw new TypeErrorEx("E_DUPLICATE_FIELD", `Dup field '${f.name}'`);
          seen.add(f.name);
          row = { kind: "TRowExtend", label: f.name, fieldType: this.infer(f.value, env, level), rest: row };
        }
        return { kind: "TRecord", row };
      }
      case "ERecExtend": {
        const bt = this.infer(e.base, env, level);
        const restVar = this.freshVar(level, new Set([e.field]));
        this.unify(bt, { kind: "TRecord", row: restVar }, level);
        const vt = this.infer(e.value, env, level);
        return { kind: "TRecord", row: { kind: "TRowExtend", label: e.field, fieldType: vt, rest: restVar } };
      }
      case "ERecRestrict": {
        const bt = this.prune(this.infer(e.base, env, level));
        if (bt.kind === "TRecord") return { kind: "TRecord", row: this.rewriteRow(bt.row, e.field, level, "E_MISSING_FIELD").rest };
        const ft = this.freshVar(level), restVar = this.freshVar(level, new Set([e.field]));
        this.unify(bt, { kind: "TRecord", row: { kind: "TRowExtend", label: e.field, fieldType: ft, rest: restVar } }, level);
        return { kind: "TRecord", row: restVar };
      }
      case "EField": {
        const tt = this.prune(this.infer(e.target, env, level));
        if (tt.kind === "TRecord") return this.prune(this.rewriteRow(tt.row, e.field, level, "E_MISSING_FIELD").fieldType);
        if (tt.kind === "TVar") {
          const ft = this.freshVar(level), rest = this.freshVar(level, new Set([e.field]));
          this.unify(tt, { kind: "TRecord", row: { kind: "TRowExtend", label: e.field, fieldType: ft, rest } }, level);
          return this.prune(ft);
        }
        throw new TypeErrorEx("E_TYPE_MISMATCH", `Field access on non-record`);
      }
      case "ERef": return { kind: "TCon", name: "Ref", args: [this.infer(e.value, env, level)] };
      case "EDeref": {
        const elem = this.freshVar(level);
        this.unify(this.infer(e.target, env, level), { kind: "TCon", name: "Ref", args: [elem] }, level);
        return this.prune(elem);
      }
      case "EAssign": {
        this.unify(this.infer(e.target, env, level), { kind: "TCon", name: "Ref", args: [this.infer(e.value, env, level)] }, level);
        return { kind: "TCon", name: "Unit", args: [] };
      }
      case "ESeq": { this.infer(e.first, env, level); return this.infer(e.second, env, level); }
      case "EAnn": {
        const at = this.resolveAnn(e.ann, new Map(), level);
        this.check(e.expr, at, env, level);
        return this.prune(at);
      }
      case "EMatch": {
        return this.checkMatch(e, null, env, level);
      }
    }
  }

  formatType(t: Type): string {
    const names = new Map<number, string>(); let idx = 0;
    const varName = (id: number): string => {
      let n = names.get(id);
      if (!n) { n = idx < 26 ? String.fromCharCode(97 + idx) : `t${idx}`; idx++; names.set(id, n); }
      return n;
    };
    const fmt = (ty: Type, wrapFun: boolean): string => {
      const p = this.prune(ty);
      if (p.kind === "TVar") return varName(p.id);
      if (p.kind === "TSkolem") return p.name;
      if (p.kind === "TCon") return p.args.length === 0 ? p.name : `${p.name}<${p.args.map((a) => fmt(a, false)).join(", ")}>`;
      if (p.kind === "TFun") { const s = `${fmt(p.param, true)} -> ${fmt(p.ret, false)}`; return wrapFun ? `(${s})` : s; }
      if (p.kind === "TForall") { const s = `forall ${p.vars.map(varName).join(" ")}. ${fmt(p.body, false)}`; return wrapFun ? `(${s})` : s; }
      if (p.kind === "TRecord") {
        const fields: Array<[string, Type]> = []; let cur = this.prune(p.row);
        while (cur.kind === "TRowExtend") { fields.push([cur.label, cur.fieldType]); cur = this.prune(cur.rest); }
        fields.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
        const body = fields.map(([k, vt]) => `${k}: ${fmt(vt, false)}`).join(", ");
        if (cur.kind === "TRowEmpty") return fields.length === 0 ? "{}" : `{ ${body} }`;
        const ts = fmt(cur, false);
        return fields.length === 0 ? `{ | ${ts} }` : `{ ${body} | ${ts} }`;
      }
      return "{}";
    };
    return fmt(t, false);
  }
}

export function typecheck(source: string): CheckResult {
  let prog;
  try { prog = parseProgram(source); }
  catch (e) { return { ok: false, code: "E_PARSE", message: e instanceof ParseError ? e.message : String(e) }; }
  const checker = new Checker();
  try {
    for (const d of prog.decls) checker.registerAdt(d);
    return { ok: true, type: checker.formatType(checker.infer(prog.expr, new Map(), 0)) };
  } catch (e) {
    if (e instanceof TypeErrorEx) return { ok: false, code: e.code, message: e.message };
    return { ok: false, code: "E_TYPE_MISMATCH", message: String(e) };
  }
}
