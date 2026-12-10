import type { BinOpKind, IRBlock, IRFunction, MBlock, MInstr, MTerm, MachineProgram, PhysReg } from "./ir.ts";
import { evalBinOp } from "./vm.ts";

interface SsaPhi {
  dst: string;
  origVar: string;
  args: Map<string, string>; // predBlockId -> ssaVar
}

type SsaInstr =
  | { kind: "Arg"; dst: string; index: number }
  | { kind: "Const"; dst: string; value: number }
  | { kind: "Copy"; dst: string; src: string }
  | { kind: "BinOp"; dst: string; op: BinOpKind; left: string; right: string }
  | { kind: "Load"; dst: string; addr: string }
  | { kind: "Store"; addr: string; val: string }
  | { kind: "LoadSlot"; dst: string; slot: number }
  | { kind: "StoreSlot"; slot: number; src: string };

type SsaTerm =
  | { kind: "Jump"; target: string }
  | { kind: "Branch"; cond: string; thenBlock: string; elseBlock: string }
  | { kind: "Return"; val: string };

interface SsaBlock {
  id: string;
  phis: SsaPhi[];
  instrs: SsaInstr[];
  term: SsaTerm;
}

const COMMUTATIVE = new Set<BinOpKind>(["add", "mul", "eq", "ne", "and", "or", "xor"]);

function getSuccs(term: SsaTerm): string[] {
  if (term.kind === "Jump") return [term.target];
  if (term.kind === "Branch") return term.thenBlock === term.elseBlock ? [term.thenBlock] : [term.thenBlock, term.elseBlock];
  return [];
}

function instrUses(ins: SsaInstr): string[] {
  switch (ins.kind) {
    case "Arg": case "Const": case "LoadSlot": return [];
    case "Copy": return [ins.src];
    case "BinOp": return [ins.left, ins.right];
    case "Load": return [ins.addr];
    case "Store": return [ins.addr, ins.val];
    case "StoreSlot": return [ins.src];
  }
}

function instrDef(ins: SsaInstr): string | null {
  switch (ins.kind) {
    case "Store": case "StoreSlot": return null;
    default: return ins.dst;
  }
}

function termUses(t: SsaTerm): string[] {
  if (t.kind === "Branch") return [t.cond];
  if (t.kind === "Return") return [t.val];
  return [];
}

function mapInstrUses(ins: SsaInstr, f: (v: string) => string): SsaInstr {
  switch (ins.kind) {
    case "Arg": case "Const": case "LoadSlot": return ins;
    case "Copy": return { ...ins, src: f(ins.src) };
    case "BinOp": return { ...ins, left: f(ins.left), right: f(ins.right) };
    case "Load": return { ...ins, addr: f(ins.addr) };
    case "Store": return { ...ins, addr: f(ins.addr), val: f(ins.val) };
    case "StoreSlot": return { ...ins, src: f(ins.src) };
  }
}

function mapTermUses(t: SsaTerm, f: (v: string) => string): SsaTerm {
  if (t.kind === "Branch") return { ...t, cond: f(t.cond) };
  if (t.kind === "Return") return { ...t, val: f(t.val) };
  return t;
}

function computeRPO(entry: string, blocks: Map<string, SsaBlock>): string[] {
  const visited = new Set<string>();
  const post: string[] = [];
  const dfs = (id: string) => {
    if (visited.has(id)) return;
    visited.add(id);
    const b = blocks.get(id);
    if (!b) return;
    for (const s of getSuccs(b.term)) dfs(s);
    post.push(id);
  };
  dfs(entry);
  post.reverse();
  return post;
}

function pruneUnreachable(entry: string, blocks: Map<string, SsaBlock>): { rpo: string[]; preds: Map<string, string[]> } {
  const rpo = computeRPO(entry, blocks);
  const keep = new Set(rpo);
  for (const id of [...blocks.keys()]) {
    if (!keep.has(id)) blocks.delete(id);
  }
  const preds = new Map<string, string[]>();
  for (const id of rpo) preds.set(id, []);
  for (const id of rpo) {
    for (const s of getSuccs(blocks.get(id)!.term)) {
      preds.get(s)!.push(id);
    }
  }
  // Remove dead pred entries from phis
  for (const id of rpo) {
    const pset = new Set(preds.get(id)!);
    for (const phi of blocks.get(id)!.phis) {
      for (const k of [...phi.args.keys()]) {
        if (!pset.has(k)) phi.args.delete(k);
      }
    }
  }
  return { rpo, preds };
}

function computeDominators(entry: string, rpo: string[], preds: Map<string, string[]>): {
  idom: Map<string, string>;
  domChildren: Map<string, string[]>;
  df: Map<string, Set<string>>;
} {
  const rpoIdx = new Map<string, number>();
  rpo.forEach((id, i) => rpoIdx.set(id, i));
  const idom = new Map<string, string>();
  idom.set(entry, entry);

  const intersect = (b1: string, b2: string): string => {
    let f1 = b1, f2 = b2;
    while (f1 !== f2) {
      while (rpoIdx.get(f1)! > rpoIdx.get(f2)!) f1 = idom.get(f1)!;
      while (rpoIdx.get(f2)! > rpoIdx.get(f1)!) f2 = idom.get(f2)!;
    }
    return f1;
  };

  let changed = true;
  while (changed) {
    changed = false;
    for (const b of rpo) {
      if (b === entry) continue;
      const ps = preds.get(b)!.filter((p) => idom.has(p));
      if (ps.length === 0) continue;
      let newIdom = ps[0];
      for (let i = 1; i < ps.length; i++) newIdom = intersect(ps[i], newIdom);
      if (idom.get(b) !== newIdom) {
        idom.set(b, newIdom);
        changed = true;
      }
    }
  }

  const domChildren = new Map<string, string[]>();
  const df = new Map<string, Set<string>>();
  for (const b of rpo) { domChildren.set(b, []); df.set(b, new Set()); }
  for (const b of rpo) {
    if (b === entry) continue;
    const p = idom.get(b)!;
    domChildren.get(p)!.push(b);
  }
  for (const b of rpo) {
    const ps = preds.get(b)!;
    if (ps.length >= 2) {
      for (const p of ps) {
        let runner = p;
        while (runner !== idom.get(b)) {
          df.get(runner)!.add(b);
          runner = idom.get(runner)!;
        }
      }
    }
  }
  return { idom, domChildren, df };
}

function buildSSA(fn: IRFunction): { entry: string; blocks: Map<string, SsaBlock>; freshName: (base: string) => string } {
  const blocks = new Map<string, SsaBlock>();
  for (const b of fn.blocks) {
    const instrs: SsaInstr[] = [];
    if (b.id === fn.entry) {
      for (let i = 0; i < fn.params.length; i++) {
        instrs.push({ kind: "Arg", dst: fn.params[i], index: i });
      }
    }
    for (const ins of b.instrs) instrs.push({ ...ins });
    blocks.set(b.id, { id: b.id, phis: [], instrs, term: { ...b.term } });
  }

  const { rpo, preds } = pruneUnreachable(fn.entry, blocks);
  const { domChildren, df } = computeDominators(fn.entry, rpo, preds);

  // Find all vars and their defining blocks
  const defBlocks = new Map<string, Set<string>>();
  for (const bid of rpo) {
    for (const ins of blocks.get(bid)!.instrs) {
      const d = instrDef(ins);
      if (d !== null) {
        if (!defBlocks.has(d)) defBlocks.set(d, new Set());
        defBlocks.get(d)!.add(bid);
      }
    }
  }

  // Cytron et al. Phi placement
  for (const [v, dbs] of defBlocks.entries()) {
    const hasPhi = new Set<string>();
    const wl = [...dbs];
    const inWL = new Set(dbs);
    while (wl.length > 0) {
      const n = wl.pop()!;
      for (const y of df.get(n)!) {
        if (!hasPhi.has(y)) {
          hasPhi.add(y);
          blocks.get(y)!.phis.push({ dst: v, origVar: v, args: new Map() });
          if (!inWL.has(y)) { inWL.add(y); wl.push(y); }
        }
      }
    }
  }

  // Rename down dominator tree
  let ver = 0;
  const freshName = (base: string) => `${base}__${++ver}`;
  const stacks = new Map<string, string[]>();
  const current = (v: string): string => {
    const st = stacks.get(v);
    if (!st || st.length === 0) return `__undef_${v}`;
    return st[st.length - 1];
  };
  const pushName = (v: string): string => {
    const n = freshName(v);
    if (!stacks.has(v)) stacks.set(v, []);
    stacks.get(v)!.push(n);
    return n;
  };

  const rename = (bid: string) => {
    const blk = blocks.get(bid)!;
    const pushed: string[] = [];
    for (const phi of blk.phis) {
      phi.dst = pushName(phi.origVar);
      pushed.push(phi.origVar);
    }
    for (let i = 0; i < blk.instrs.length; i++) {
      let ins = mapInstrUses(blk.instrs[i], current);
      const d = instrDef(ins);
      if (d !== null) {
        const nd = pushName(d);
        pushed.push(d);
        ins = { ...ins, dst: nd } as SsaInstr;
      }
      blk.instrs[i] = ins;
    }
    blk.term = mapTermUses(blk.term, current);

    for (const succId of getSuccs(blk.term)) {
      const sb = blocks.get(succId)!;
      for (const phi of sb.phis) {
        phi.args.set(bid, current(phi.origVar));
      }
    }
    for (const ch of domChildren.get(bid)!) rename(ch);
    for (let i = pushed.length - 1; i >= 0; i--) stacks.get(pushed[i])!.pop();
  };
  rename(fn.entry);
  return { entry: fn.entry, blocks, freshName };
}

// Wegman-Zadeck Sparse Conditional Constant Propagation (SCCP)
function runSCCP(entry: string, blocks: Map<string, SsaBlock>): void {
  type Lat = { kind: "top" } | { kind: "const"; val: number } | { kind: "bottom" };
  const lat = new Map<string, Lat>();
  const getLat = (v: string): Lat => lat.get(v) ?? { kind: "top" };

  // Build SSA use-def map
  const users = new Map<string, Array<{ bid: string; phi?: SsaPhi; instr?: SsaInstr; isTerm?: boolean }>>();
  const addUse = (v: string, u: { bid: string; phi?: SsaPhi; instr?: SsaInstr; isTerm?: boolean }) => {
    if (!users.has(v)) users.set(v, []);
    users.get(v)!.push(u);
  };
  for (const [bid, blk] of blocks.entries()) {
    for (const phi of blk.phis) for (const av of phi.args.values()) addUse(av, { bid, phi });
    for (const ins of blk.instrs) for (const u of instrUses(ins)) addUse(u, { bid, instr: ins });
    for (const u of termUses(blk.term)) addUse(u, { bid, isTerm: true });
  }

  const execBlocks = new Set<string>();
  const execEdges = new Set<string>();
  const edgeKey = (a: string, b: string) => `${a}->${b}`;
  const cfgWL: Array<[string | null, string]> = [[null, entry]];
  const ssaWL: string[] = [];

  const updateLat = (v: string, next: Lat) => {
    const cur = getLat(v);
    if (cur.kind === "bottom") return;
    if (cur.kind === "const" && next.kind === "const" && cur.val === next.val) return;
    if (cur.kind === "top" && next.kind === "top") return;
    const merged: Lat =
      cur.kind === "top" ? next :
      next.kind === "top" ? cur :
      (cur.kind === "const" && next.kind === "const" && cur.val === next.val) ? cur :
      { kind: "bottom" };
    if (merged.kind !== cur.kind || (merged.kind === "const" && cur.kind === "const" && merged.val !== cur.val)) {
      lat.set(v, merged);
      ssaWL.push(v);
    }
  };

  const evalPhi = (bid: string, phi: SsaPhi) => {
    let acc: Lat = { kind: "top" };
    for (const [pred, av] of phi.args.entries()) {
      if (!execEdges.has(edgeKey(pred, bid))) continue;
      const al = getLat(av);
      if (al.kind === "top") continue;
      if (al.kind === "bottom") { acc = { kind: "bottom" }; break; }
      if (acc.kind === "top") acc = al;
      else if (acc.kind === "const" && acc.val !== al.val) { acc = { kind: "bottom" }; break; }
    }
    updateLat(phi.dst, acc);
  };

  const evalInstr = (ins: SsaInstr) => {
    switch (ins.kind) {
      case "Arg": case "Load": case "LoadSlot":
        updateLat(ins.dst, { kind: "bottom" }); break;
      case "Const":
        updateLat(ins.dst, { kind: "const", val: ins.value | 0 }); break;
      case "Copy":
        updateLat(ins.dst, getLat(ins.src)); break;
      case "BinOp": {
        if (ins.left === ins.right) {
          if (ins.op === "sub" || ins.op === "xor") { updateLat(ins.dst, { kind: "const", val: 0 }); return; }
          if (ins.op === "eq" || ins.op === "le") { updateLat(ins.dst, { kind: "const", val: 1 }); return; }
          if (ins.op === "ne" || ins.op === "lt") { updateLat(ins.dst, { kind: "const", val: 0 }); return; }
        }
        const l = getLat(ins.left), r = getLat(ins.right);
        if (l.kind === "const" && r.kind === "const") {
          updateLat(ins.dst, { kind: "const", val: evalBinOp(ins.op, l.val, r.val) });
        } else if (
          (ins.op === "mul" || ins.op === "and") &&
          ((l.kind === "const" && l.val === 0) || (r.kind === "const" && r.val === 0))
        ) {
          updateLat(ins.dst, { kind: "const", val: 0 });
        } else if (l.kind === "bottom" || r.kind === "bottom") {
          updateLat(ins.dst, { kind: "bottom" });
        }
        break;
      }
      case "Store": case "StoreSlot": break;
    }
  };

  const evalTerm = (bid: string, t: SsaTerm) => {
    if (t.kind === "Jump") {
      cfgWL.push([bid, t.target]);
    } else if (t.kind === "Branch") {
      const cl = getLat(t.cond);
      if (cl.kind === "const") {
        cfgWL.push([bid, cl.val !== 0 ? t.thenBlock : t.elseBlock]);
      } else if (cl.kind === "bottom") {
        cfgWL.push([bid, t.thenBlock]);
        cfgWL.push([bid, t.elseBlock]);
      }
    }
  };

  while (cfgWL.length > 0 || ssaWL.length > 0) {
    while (cfgWL.length > 0) {
      const [from, to] = cfgWL.pop()!;
      if (from !== null) {
        const ek = edgeKey(from, to);
        if (execEdges.has(ek)) continue;
        execEdges.add(ek);
      }
      const blk = blocks.get(to)!;
      for (const phi of blk.phis) evalPhi(to, phi);
      if (!execBlocks.has(to)) {
        execBlocks.add(to);
        for (const ins of blk.instrs) evalInstr(ins);
        evalTerm(to, blk.term);
      }
    }
    while (ssaWL.length > 0) {
      const v = ssaWL.pop()!;
      for (const u of users.get(v) ?? []) {
        if (!execBlocks.has(u.bid)) continue;
        if (u.phi) evalPhi(u.bid, u.phi);
        else if (u.instr) evalInstr(u.instr);
        else if (u.isTerm) evalTerm(u.bid, blocks.get(u.bid)!.term);
      }
    }
  }

  // Rewrite constants and folded branches!
  for (const [bid, blk] of blocks.entries()) {
    if (!execBlocks.has(bid)) continue;
    const keptPhis: SsaPhi[] = [];
    for (const phi of blk.phis) {
      const l = getLat(phi.dst);
      if (l.kind === "const") {
        blk.instrs.unshift({ kind: "Const", dst: phi.dst, value: l.val });
      } else {
        // Drop non-executable incoming edges
        for (const pred of [...phi.args.keys()]) {
          if (!execEdges.has(edgeKey(pred, bid))) phi.args.delete(pred);
        }
        keptPhis.push(phi);
      }
    }
    blk.phis = keptPhis;
    for (let i = 0; i < blk.instrs.length; i++) {
      const ins = blk.instrs[i];
      const d = instrDef(ins);
      if (d !== null && ins.kind !== "Load" && ins.kind !== "Arg") {
        const l = getLat(d);
        if (l.kind === "const") {
          blk.instrs[i] = { kind: "Const", dst: d, value: l.val };
        }
      }
    }
    if (blk.term.kind === "Branch") {
      const cl = getLat(blk.term.cond);
      if (cl.kind === "const") {
        blk.term = { kind: "Jump", target: cl.val !== 0 ? blk.term.thenBlock : blk.term.elseBlock };
      }
    }
  }
  pruneUnreachable(entry, blocks);
}

// Scoped Dominator-Tree GVN + Algebraic Identities + Copy/Trivial-Phi Propagation
function runGVN(entry: string, blocks: Map<string, SsaBlock>): void {
  const { rpo, preds } = pruneUnreachable(entry, blocks);
  const { domChildren } = computeDominators(entry, rpo, preds);

  const alias = new Map<string, string>();
  const constVal = new Map<string, number>();
  const resolve = (v: string): string => {
    let cur = v;
    const seen = new Set<string>();
    while (alias.has(cur) && !seen.has(cur)) {
      seen.add(cur);
      cur = alias.get(cur)!;
    }
    return cur;
  };

  const scopes: Array<Map<string, string>> = [];
  const lookupExpr = (key: string): string | undefined => {
    for (let i = scopes.length - 1; i >= 0; i--) {
      const hit = scopes[i].get(key);
      if (hit !== undefined) return hit;
    }
    return undefined;
  };

  const visit = (bid: string) => {
    const blk = blocks.get(bid)!;
    const scope = new Map<string, string>();
    scopes.push(scope);

    // Trivial phi simplification
    const newPhis: SsaPhi[] = [];
    for (const phi of blk.phis) {
      let unique: string | null = null;
      let trivial = true;
      for (const [p, av] of phi.args.entries()) {
        const rv = resolve(av);
        phi.args.set(p, rv);
        if (rv === phi.dst) continue;
        if (unique === null) unique = rv;
        else if (unique !== rv) { trivial = false; break; }
      }
      if (trivial && unique !== null) {
        alias.set(phi.dst, unique);
      } else {
        newPhis.push(phi);
      }
    }
    blk.phis = newPhis;

    const newInstrs: SsaInstr[] = [];
    for (const rawIns of blk.instrs) {
      const ins = mapInstrUses(rawIns, resolve);
      if (ins.kind === "Copy") {
        alias.set(ins.dst, ins.src);
        continue;
      }
      if (ins.kind === "Const") {
        const key = `C:${ins.value | 0}`;
        const prev = lookupExpr(key);
        if (prev !== undefined) {
          alias.set(ins.dst, prev);
          continue;
        }
        scope.set(key, ins.dst);
        constVal.set(ins.dst, ins.value | 0);
        newInstrs.push(ins);
        continue;
      }
      if (ins.kind === "BinOp") {
        const lc = constVal.get(ins.left);
        const rc = constVal.get(ins.right);
        // Constant fold
        if (lc !== undefined && rc !== undefined) {
          const fv = evalBinOp(ins.op, lc, rc);
          const key = `C:${fv}`;
          const prev = lookupExpr(key);
          if (prev !== undefined) { alias.set(ins.dst, prev); continue; }
          scope.set(key, ins.dst);
          constVal.set(ins.dst, fv);
          newInstrs.push({ kind: "Const", dst: ins.dst, value: fv });
          continue;
        }
        // Algebraic identities
        if (ins.op === "add" && rc === 0) { alias.set(ins.dst, ins.left); continue; }
        if (ins.op === "add" && lc === 0) { alias.set(ins.dst, ins.right); continue; }
        if (ins.op === "sub" && rc === 0) { alias.set(ins.dst, ins.left); continue; }
        if (ins.op === "mul" && rc === 1) { alias.set(ins.dst, ins.left); continue; }
        if (ins.op === "mul" && lc === 1) { alias.set(ins.dst, ins.right); continue; }
        if ((ins.op === "mul" || ins.op === "and") && (lc === 0 || rc === 0)) {
          const key = "C:0";
          const prev = lookupExpr(key);
          if (prev !== undefined) { alias.set(ins.dst, prev); continue; }
          scope.set(key, ins.dst); constVal.set(ins.dst, 0);
          newInstrs.push({ kind: "Const", dst: ins.dst, value: 0 });
          continue;
        }
        if (ins.op === "or" && rc === 0) { alias.set(ins.dst, ins.left); continue; }
        if (ins.op === "or" && lc === 0) { alias.set(ins.dst, ins.right); continue; }
        if (ins.op === "xor" && rc === 0) { alias.set(ins.dst, ins.left); continue; }
        if (ins.op === "xor" && lc === 0) { alias.set(ins.dst, ins.right); continue; }
        if (ins.left === ins.right) {
          if (ins.op === "and" || ins.op === "or") { alias.set(ins.dst, ins.left); continue; }
          if (ins.op === "sub" || ins.op === "xor" || ins.op === "lt" || ins.op === "ne") {
            const key = "C:0"; const prev = lookupExpr(key);
            if (prev !== undefined) { alias.set(ins.dst, prev); continue; }
            scope.set(key, ins.dst); constVal.set(ins.dst, 0);
            newInstrs.push({ kind: "Const", dst: ins.dst, value: 0 });
            continue;
          }
          if (ins.op === "eq" || ins.op === "le") {
            const key = "C:1"; const prev = lookupExpr(key);
            if (prev !== undefined) { alias.set(ins.dst, prev); continue; }
            scope.set(key, ins.dst); constVal.set(ins.dst, 1);
            newInstrs.push({ kind: "Const", dst: ins.dst, value: 1 });
            continue;
          }
        }
        // GVN lookup with commutative canonicalization
        let l = ins.left, r = ins.right;
        if (COMMUTATIVE.has(ins.op) && l > r) { const tmp = l; l = r; r = tmp; }
        const ekey = `B:${ins.op}:${l}:${r}`;
        const hit = lookupExpr(ekey);
        if (hit !== undefined) {
          alias.set(ins.dst, hit);
          continue;
        }
        scope.set(ekey, ins.dst);
        newInstrs.push(ins);
        continue;
      }
      newInstrs.push(ins);
    }
    blk.instrs = newInstrs;
    blk.term = mapTermUses(blk.term, resolve);

    // Update successor phi args for edges coming from bid
    for (const s of getSuccs(blk.term)) {
      for (const phi of blocks.get(s)!.phis) {
        const av = phi.args.get(bid);
        if (av !== undefined) phi.args.set(bid, resolve(av));
      }
    }

    for (const ch of domChildren.get(bid)!) visit(ch);
    scopes.pop();
  };
  visit(entry);

  // Final pass to rewrite any remaining phi args pointing to aliased vars
  for (const blk of blocks.values()) {
    for (const phi of blk.phis) {
      for (const [p, av] of phi.args.entries()) phi.args.set(p, resolve(av));
    }
    blk.instrs = blk.instrs.map((ins) => mapInstrUses(ins, resolve));
    blk.term = mapTermUses(blk.term, resolve);
  }
}

function runDCE(entry: string, blocks: Map<string, SsaBlock>): void {
  // Build def map
  const defBy = new Map<string, { phi?: SsaPhi; instr?: SsaInstr }>();
  for (const blk of blocks.values()) {
    for (const phi of blk.phis) defBy.set(phi.dst, { phi });
    for (const ins of blk.instrs) {
      const d = instrDef(ins);
      if (d !== null) defBy.set(d, { instr: ins });
    }
  }
  const live = new Set<string>();
  const wl: string[] = [];
  const mark = (v: string) => { if (!live.has(v)) { live.add(v); wl.push(v); } };

  for (const blk of blocks.values()) {
    for (const ins of blk.instrs) {
      if (ins.kind === "Store") {
        for (const u of instrUses(ins)) mark(u);
      }
    }
    for (const u of termUses(blk.term)) mark(u);
  }
  while (wl.length > 0) {
    const v = wl.pop()!;
    const d = defBy.get(v);
    if (!d) continue;
    if (d.phi) { for (const av of d.phi.args.values()) mark(av); }
    else if (d.instr) { for (const u of instrUses(d.instr)) mark(u); }
  }
  for (const blk of blocks.values()) {
    blk.phis = blk.phis.filter((p) => live.has(p.dst));
    blk.instrs = blk.instrs.filter((ins) => {
      if (ins.kind === "Store") return true;
      const d = instrDef(ins);
      return d === null || live.has(d);
    });
  }
  pruneUnreachable(entry, blocks);
}

// SSA Phi Destruction: Critical-Edge Splitting + Parallel-Copy Sequentialization
function destructSSA(entry: string, blocks: Map<string, SsaBlock>, freshName: (b: string) => string): void {
  const { rpo, preds } = pruneUnreachable(entry, blocks);
  let splitCount = 0;

  // 1. Split critical edges into blocks that have Phis
  for (const bid of [...rpo]) {
    const blk = blocks.get(bid)!;
    const succs = getSuccs(blk.term);
    if (succs.length <= 1) continue;
    if (blk.term.kind !== "Branch") continue;
    for (const side of ["thenBlock", "elseBlock"] as const) {
      const target = blk.term[side];
      const tb = blocks.get(target)!;
      if (tb.phis.length === 0) continue;
      if (preds.get(target)!.length <= 1) continue;
      const edgeBlkId = `__crit_${++splitCount}_${bid}_${target}`;
      blocks.set(edgeBlkId, {
        id: edgeBlkId,
        phis: [],
        instrs: [],
        term: { kind: "Jump", target },
      });
      blk.term = { ...blk.term, [side]: edgeBlkId };
      for (const phi of tb.phis) {
        const av = phi.args.get(bid);
        if (av !== undefined) {
          phi.args.delete(bid);
          phi.args.set(edgeBlkId, av);
        }
      }
    }
  }

  // 2. Collect parallel copies per predecessor block
  const parCopies = new Map<string, Array<{ dst: string; src: string }>>();
  for (const blk of blocks.values()) {
    for (const phi of blk.phis) {
      for (const [pred, src] of phi.args.entries()) {
        if (phi.dst === src) continue;
        if (!parCopies.has(pred)) parCopies.set(pred, []);
        parCopies.get(pred)!.push({ dst: phi.dst, src });
      }
    }
    blk.phis = [];
  }

  // 3. Sequentialize parallel copies cleanly (handling arbitrary cycles & chains!)
  for (const [pred, rawPairs] of parCopies.entries()) {
    const pairs = rawPairs.filter((p) => p.dst !== p.src);
    const emitted: SsaInstr[] = [];
    while (pairs.length > 0) {
      // Find a copy whose dst is NOT read by any remaining copy
      const srcs = new Set(pairs.map((p) => p.src));
      const readyIdx = pairs.findIndex((p) => !srcs.has(p.dst));
      if (readyIdx !== -1) {
        const [p] = pairs.splice(readyIdx, 1);
        emitted.push({ kind: "Copy", dst: p.dst, src: p.src });
      } else {
        // Pure cycle! Break cycle with fresh temp: tmp = dst; rewrite src==dst -> tmp
        const p = pairs[0];
        const tmp = freshName("__swap");
        emitted.push({ kind: "Copy", dst: tmp, src: p.dst });
        for (const q of pairs) {
          if (q.src === p.dst) q.src = tmp;
        }
      }
    }
    blocks.get(pred)!.instrs.push(...emitted);
  }
}

// Backward Dataflow Liveness + Chaitin-Briggs K=4 Graph-Coloring Register Allocator with Spilling!

function mergeLinearBlocks(entry: string, blocks: Map<string, SsaBlock>): void {
  let changed = true;
  while (changed) {
    changed = false;
    const { rpo, preds } = pruneUnreachable(entry, blocks);
    for (const bid of rpo) {
      const blk = blocks.get(bid);
      if (!blk || blk.term.kind !== "Jump") continue;
      const target = blk.term.target;
      if (target === bid || target === entry) continue;
      const tpreds = preds.get(target) ?? [];
      if (tpreds.length === 1 && tpreds[0] === bid) {
        const tb = blocks.get(target)!;
        if (tb.phis.length === 0) {
          blk.instrs.push(...tb.instrs);
          blk.term = tb.term;
          blocks.delete(target);
          changed = true;
          break;
        }
      }
    }
  }
}

function allocateRegisters(entry: string, blocks: Map<string, SsaBlock>, freshName: (b: string) => string): MachineProgram {
  const K = 4;
  let nextSlot = 0;
  const spillSlots = new Map<string, number>();
  const noSpill = new Set<string>(); // tiny 1-instruction reload/spill temps should never be re-spilled

  for (let round = 0; round < 32; round++) {
    const { rpo } = pruneUnreachable(entry, blocks);
    const liveIn = new Map<string, Set<string>>();
    const liveOut = new Map<string, Set<string>>();
    for (const bid of rpo) { liveIn.set(bid, new Set()); liveOut.set(bid, new Set()); }

    // Fixed-point backward liveness
    let changed = true;
    while (changed) {
      changed = false;
      for (let i = rpo.length - 1; i >= 0; i--) {
        const bid = rpo[i];
        const blk = blocks.get(bid)!;
        const out = new Set<string>();
        for (const s of getSuccs(blk.term)) {
          for (const v of liveIn.get(s)!) out.add(v);
        }
        const cur = new Set<string>(out);
        for (const u of termUses(blk.term)) cur.add(u);
        for (let j = blk.instrs.length - 1; j >= 0; j--) {
          const ins = blk.instrs[j];
          const d = instrDef(ins);
          if (d !== null) cur.delete(d);
          for (const u of instrUses(ins)) cur.add(u);
        }
        const prevIn = liveIn.get(bid)!;
        const prevOut = liveOut.get(bid)!;
        if (cur.size !== prevIn.size || out.size !== prevOut.size ||
            [...cur].some((x) => !prevIn.has(x)) || [...out].some((x) => !prevOut.has(x))) {
          liveIn.set(bid, cur);
          liveOut.set(bid, out);
          changed = true;
        }
      }
    }

    // Build interference graph + move-affinity + use-counts
    const allVars = new Set<string>();
    const adj = new Map<string, Set<string>>();
    const movePrefs = new Map<string, Set<string>>();
    const useCost = new Map<string, number>();
    const ensure = (v: string) => {
      allVars.add(v);
      if (!adj.has(v)) adj.set(v, new Set());
      if (!movePrefs.has(v)) movePrefs.set(v, new Set());
    };
    const addEdge = (a: string, b: string) => {
      if (a === b) return;
      ensure(a); ensure(b);
      adj.get(a)!.add(b);
      adj.get(b)!.add(a);
    };

    for (const bid of rpo) {
      const blk = blocks.get(bid)!;
      const live = new Set<string>(liveOut.get(bid)!);
      for (const u of termUses(blk.term)) {
        ensure(u); live.add(u);
        useCost.set(u, (useCost.get(u) ?? 0) + 1);
      }
      // Make all simultaneously live values interfere pairwise at block exit/uses
      for (let j = blk.instrs.length - 1; j >= 0; j--) {
        const ins = blk.instrs[j];
        const d = instrDef(ins);
        const uses = instrUses(ins);
        if (d !== null) {
          ensure(d);
          useCost.set(d, (useCost.get(d) ?? 0) + 1);
          for (const lv of live) {
            if (lv === d) continue;
            if (ins.kind === "Copy" && lv === ins.src) continue;
            addEdge(d, lv);
          }
          if (ins.kind === "Copy" && ins.dst !== ins.src) {
            ensure(ins.src);
            movePrefs.get(ins.dst)!.add(ins.src);
            movePrefs.get(ins.src)!.add(ins.dst);
          }
          live.delete(d);
        }
        for (const u of uses) {
          ensure(u);
          useCost.set(u, (useCost.get(u) ?? 0) + 1);
          live.add(u);
        }
      }
      // Pairwise interference at block entry liveIn (for args/undefs)
      const entryLive = [...live];
      for (let a = 0; a < entryLive.length; a++) {
        for (let b = a + 1; b < entryLive.length; b++) {
          addEdge(entryLive[a], entryLive[b]);
        }
      }
    }


    // Briggs conservative copy coalescing: merge non-interfering Copy(dst, src) if merged node has < K high-degree neighbors!
    const parent = new Map<string, string>();
    const find = (x: string): string => {
      let cur = x;
      while (parent.has(cur) && parent.get(cur) !== cur) cur = parent.get(cur)!;
      let p = x;
      while (parent.has(p) && parent.get(p) !== cur) { const nx = parent.get(p)!; parent.set(p, cur); p = nx; }
      return cur;
    };
    for (const v of allVars) parent.set(v, v);
    let coalesced = true;
    while (coalesced) {
      coalesced = false;
      for (const v of [...allVars]) {
        const rv = find(v);
        if (rv !== v) continue;
        for (const u of [...movePrefs.get(rv)!]) {
          const ru = find(u);
          if (ru === rv) continue;
          if (adj.get(rv)!.has(ru)) continue;
          // Briggs criterion: combined neighbors with degree >= K must be < K
          const union = new Set<string>([...adj.get(rv)!, ...adj.get(ru)!]);
          let hiDeg = 0;
          for (const nb of union) {
            if (adj.get(nb)!.size >= K) hiDeg++;
          }
          if (hiDeg < K) {
            // Merge ru into rv
            parent.set(ru, rv);
            for (const nb of adj.get(ru)!) {
              adj.get(nb)!.delete(ru);
              adj.get(nb)!.add(rv);
              adj.get(rv)!.add(nb);
            }
            adj.get(ru)!.clear();
            for (const mp of movePrefs.get(ru)!) {
              const rmp = find(mp);
              if (rmp !== rv) { movePrefs.get(rv)!.add(rmp); movePrefs.get(rmp)!.add(rv); }
            }
            movePrefs.get(rv)!.delete(ru);
            movePrefs.get(rv)!.delete(rv);
            useCost.set(rv, (useCost.get(rv) ?? 0) + (useCost.get(ru) ?? 0));
            if (noSpill.has(ru)) noSpill.add(rv);
            allVars.delete(ru);
            coalesced = true;
            break;
          }
        }
        if (coalesced) break;
      }
    }

    const defCounts0 = new Map<string, number>();
    const constVals0 = new Map<string, number>();
    for (const bid of rpo) {
      for (const ins of blocks.get(bid)!.instrs) {
        const d = instrDef(ins);
        if (d !== null) {
          const rd = find(d);
          defCounts0.set(rd, (defCounts0.get(rd) ?? 0) + 1);
          if (ins.kind === "Const") constVals0.set(rd, ins.value);
          else constVals0.delete(rd);
        }
      }
    }
    const isRemat = (v: string) => constVals0.has(v) && defCounts0.get(v) === 1;

    // Chaitin-Briggs Simplify + Potential Spill Stack
    const remaining = new Set<string>(allVars);
    const stack: string[] = [];
    const deg = (v: string): number => {
      let c = 0;
      for (const n of adj.get(v)!) if (remaining.has(n)) c++;
      return c;
    };

    while (remaining.size > 0) {
      let pick: string | null = null;
      for (const v of remaining) {
        if (deg(v) < K) { pick = v; break; }
      }
      if (pick === null) {
        // Choose best spill candidate: lowest (cost / deg), preferring spillable vars
        let bestScore = Infinity;
        for (const v of remaining) {
          const d = Math.max(1, deg(v));
          const baseCost = noSpill.has(v) ? 1e9 : isRemat(v) ? 0.001 : (useCost.get(v) ?? 1);
          const sc = baseCost / d;
          if (sc < bestScore) { bestScore = sc; pick = v; }
        }
      }
      remaining.delete(pick!);
      stack.push(pick!);
    }

    // Select phase with move-preference biased coloring
    const color = new Map<string, PhysReg>();
    const actualSpills: string[] = [];
    for (let i = stack.length - 1; i >= 0; i--) {
      const v = stack[i];
      const used = new Set<number>();
      for (const n of adj.get(v)!) {
        const nc = color.get(n);
        if (nc !== undefined) used.add(nc);
      }
      let chosen: PhysReg | null = null;
      // Prefer color of a move-related partner if available!
      for (const pref of movePrefs.get(v)!) {
        const pc = color.get(pref);
        if (pc !== undefined && !used.has(pc)) { chosen = pc; break; }
      }
      if (chosen === null) {
        for (let r = 0 as PhysReg; r < K; r = (r + 1) as PhysReg) {
          if (!used.has(r)) { chosen = r; break; }
        }
      }
      if (chosen !== null) color.set(v, chosen);
      else actualSpills.push(v);
    }

    if (actualSpills.length === 0) {
      // Emit MachineProgram!
      const mblocks: MBlock[] = [];
      for (const bid of rpo) {
        const blk = blocks.get(bid)!;
        const minstrs: MInstr[] = [];
        const rc = (v: string): PhysReg => {
          const c = color.get(find(v));
          if (c === undefined) throw new Error(`Uncolored vreg ${v}`);
          return c;
        };
        for (const ins of blk.instrs) {
          switch (ins.kind) {
            case "Arg": minstrs.push({ kind: "MArg", dst: rc(ins.dst), index: ins.index }); break;
            case "Const": minstrs.push({ kind: "MConst", dst: rc(ins.dst), value: ins.value | 0 }); break;
            case "Copy": {
              const d = rc(ins.dst), s = rc(ins.src);
              if (d !== s) minstrs.push({ kind: "MMov", dst: d, src: s });
              break;
            }
            case "BinOp": minstrs.push({ kind: "MBinOp", dst: rc(ins.dst), op: ins.op, left: rc(ins.left), right: rc(ins.right) }); break;
            case "Load": minstrs.push({ kind: "MLoad", dst: rc(ins.dst), addr: rc(ins.addr) }); break;
            case "Store": minstrs.push({ kind: "MStore", addr: rc(ins.addr), val: rc(ins.val) }); break;
            case "LoadSlot": minstrs.push({ kind: "MLoadSlot", dst: rc(ins.dst), slot: ins.slot }); break;
            case "StoreSlot": minstrs.push({ kind: "MStoreSlot", slot: ins.slot, src: rc(ins.src) }); break;
          }
        }
        let mterm: MTerm;
        if (blk.term.kind === "Jump") mterm = { kind: "MJump", target: blk.term.target };
        else if (blk.term.kind === "Branch") mterm = { kind: "MBranch", cond: rc(blk.term.cond), thenBlock: blk.term.thenBlock, elseBlock: blk.term.elseBlock };
        else mterm = { kind: "MReturn", val: rc(blk.term.val) };
        mblocks.push({ id: bid, instrs: minstrs, term: mterm });
      }
      return { entry, blocks: mblocks };
    }

    // Identify single-def Const vregs eligible for zero-spill Constant Rematerialization!
    const defCounts = new Map<string, number>();
    const constVals = new Map<string, number>();
    for (const bid of rpo) {
      for (const ins of blocks.get(bid)!.instrs) {
        const d = instrDef(ins);
        if (d !== null) {
          defCounts.set(d, (defCounts.get(d) ?? 0) + 1);
          if (ins.kind === "Const") constVals.set(d, ins.value);
          else constVals.delete(d);
        }
      }
    }
    const rematConst = new Map<string, number>();
    for (const [v, val] of constVals.entries()) {
      if (defCounts.get(v) === 1) rematConst.set(v, val);
    }

    // Rewrite spilled variables: rematerialize pure Consts, LoadSlot/StoreSlot for non-Consts!
    const spillSet = new Set<string>();
    for (const v of parent.keys()) if (actualSpills.includes(find(v))) spillSet.add(v);
    for (const v of spillSet) {
      if (rematConst.has(v)) continue;
      const rep = find(v);
      if (!spillSlots.has(rep)) spillSlots.set(rep, nextSlot++);
      spillSlots.set(v, spillSlots.get(rep)!);
    }
    for (const bid of rpo) {
      const blk = blocks.get(bid)!;
      const rewritten: SsaInstr[] = [];
      for (const ins of blk.instrs) {
        const d0 = instrDef(ins);
        if (d0 !== null && spillSet.has(d0) && rematConst.has(d0)) {
          // Drop original hoisted Const def; rematerialized at each use!
          continue;
        }
        const reloadMap = new Map<string, string>();
        for (const u of instrUses(ins)) {
          if (spillSet.has(u) && !reloadMap.has(u)) {
            const t = freshName("__rl");
            noSpill.add(t);
            reloadMap.set(u, t);
            if (rematConst.has(u)) {
              rewritten.push({ kind: "Const", dst: t, value: rematConst.get(u)! });
            } else {
              rewritten.push({ kind: "LoadSlot", dst: t, slot: spillSlots.get(u)! });
            }
          }
        }
        let nins = mapInstrUses(ins, (v) => reloadMap.get(v) ?? v);
        const d = instrDef(nins);
        if (d !== null && spillSet.has(d)) {
          const t = freshName("__sp");
          noSpill.add(t);
          nins = { ...nins, dst: t } as SsaInstr;
          rewritten.push(nins);
          rewritten.push({ kind: "StoreSlot", slot: spillSlots.get(d)!, src: t });
        } else {
          rewritten.push(nins);
        }
      }
      const termReload = new Map<string, string>();
      for (const u of termUses(blk.term)) {
        if (spillSet.has(u) && !termReload.has(u)) {
          const t = freshName("__rl");
          noSpill.add(t);
          termReload.set(u, t);
          if (rematConst.has(u)) {
            rewritten.push({ kind: "Const", dst: t, value: rematConst.get(u)! });
          } else {
            rewritten.push({ kind: "LoadSlot", dst: t, slot: spillSlots.get(u)! });
          }
        }
      }
      blk.instrs = rewritten;
      blk.term = mapTermUses(blk.term, (v) => termReload.get(v) ?? v);
    }
  }
  throw new Error("Register allocation did not converge");
}

export function compile(fn: IRFunction): MachineProgram {
  const { entry, blocks, freshName } = buildSSA(fn);
  // Iterate SCCP -> GVN -> DCE twice so simplifications cascade cleanly!
  runSCCP(entry, blocks);
  runGVN(entry, blocks);
  runDCE(entry, blocks);
  runSCCP(entry, blocks);
  runGVN(entry, blocks);
  runDCE(entry, blocks);
  destructSSA(entry, blocks, freshName);
  mergeLinearBlocks(entry, blocks);
  return allocateRegisters(entry, blocks, freshName);
}
