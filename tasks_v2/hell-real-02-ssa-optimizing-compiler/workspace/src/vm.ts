import type { BinOpKind, IRFunction, MachineProgram, PhysReg } from "./ir.ts";

export function evalBinOp(op: BinOpKind, a: number, b: number): number {
  const x = a | 0;
  const y = b | 0;
  switch (op) {
    case "add": return (x + y) | 0;
    case "sub": return (x - y) | 0;
    case "mul": return Math.imul(x, y);
    case "div": return y === 0 ? 0 : Math.trunc(x / y) | 0;
    case "mod": return y === 0 ? 0 : (x - Math.imul(Math.trunc(x / y) | 0, y)) | 0;
    case "lt": return x < y ? 1 : 0;
    case "le": return x <= y ? 1 : 0;
    case "eq": return x === y ? 1 : 0;
    case "ne": return x !== y ? 1 : 0;
    case "and": return (x & y) | 0;
    case "or": return (x | y) | 0;
    case "xor": return (x ^ y) | 0;
  }
}

export interface ExecResult {
  value: number;
  mem: Map<number, number>;
  dynamicInstrs: number;
  spillOps: number;
  staticInstrs: number;
  staticBinOps: number;
  staticBlocks: number;
}

export function evalIR(
  fn: IRFunction,
  args: number[],
  initMem: Map<number, number> = new Map(),
  maxSteps = 500_000
): ExecResult {
  const bmap = new Map(fn.blocks.map((b) => [b.id, b]));
  const env = new Map<string, number>();
  for (let i = 0; i < fn.params.length; i++) env.set(fn.params[i], (args[i] ?? 0) | 0);
  const mem = new Map<number, number>(initMem);
  let cur = fn.entry;
  let steps = 0;
  const getVar = (name: string): number => {
    const v = env.get(name);
    if (v === undefined) throw new Error(`IR read of undefined var '${name}'`);
    return v;
  };
  while (true) {
    const blk = bmap.get(cur);
    if (!blk) throw new Error(`Missing IR block '${cur}'`);
    for (const ins of blk.instrs) {
      if (++steps > maxSteps) throw new Error("IR execution step limit exceeded");
      switch (ins.kind) {
        case "Const": env.set(ins.dst, ins.value | 0); break;
        case "Copy": env.set(ins.dst, getVar(ins.src)); break;
        case "BinOp": env.set(ins.dst, evalBinOp(ins.op, getVar(ins.left), getVar(ins.right))); break;
        case "Load": env.set(ins.dst, (mem.get(getVar(ins.addr)) ?? 0) | 0); break;
        case "Store": mem.set(getVar(ins.addr), getVar(ins.val)); break;
      }
    }
    const t = blk.term;
    if (t.kind === "Jump") cur = t.target;
    else if (t.kind === "Branch") cur = getVar(t.cond) !== 0 ? t.thenBlock : t.elseBlock;
    else {
      return {
        value: getVar(t.val),
        mem,
        dynamicInstrs: steps,
        spillOps: 0,
        staticInstrs: fn.blocks.reduce((s, b) => s + b.instrs.length, 0),
        staticBinOps: fn.blocks.reduce((s, b) => s + b.instrs.filter((i) => i.kind === "BinOp").length, 0),
        staticBlocks: fn.blocks.length,
      };
    }
  }
}

function assertReg(r: number): PhysReg {
  if (!Number.isInteger(r) || r < 0 || r > 3) {
    throw new Error(`Invalid physical register r${r} (only 0..3 allowed!)`);
  }
  return r as PhysReg;
}

export function evalMachine(
  prog: MachineProgram,
  args: number[],
  initMem: Map<number, number> = new Map(),
  maxSteps = 500_000
): ExecResult {
  const bmap = new Map(prog.blocks.map((b) => [b.id, b]));
  let staticInstrs = 0;
  let staticBinOps = 0;
  for (const b of prog.blocks) {
    staticInstrs += b.instrs.length;
    for (const ins of b.instrs) {
      if (ins.kind === "MBinOp") staticBinOps++;
      if ("dst" in ins) assertReg(ins.dst);
      if ("src" in ins) assertReg(ins.src);
      if ("left" in ins) assertReg(ins.left);
      if ("right" in ins) assertReg(ins.right);
      if ("addr" in ins) assertReg(ins.addr);
      if ("val" in ins) assertReg(ins.val);
      if ("slot" in ins && (!Number.isInteger(ins.slot) || ins.slot < 0)) {
        throw new Error(`Invalid stack slot ${ins.slot}`);
      }
    }
    if (b.term.kind === "MBranch") assertReg(b.term.cond);
    if (b.term.kind === "MReturn") assertReg(b.term.val);
  }

  const regs = new Int32Array(4);
  const defined = [false, false, false, false];
  const slots = new Map<number, number>();
  const mem = new Map<number, number>(initMem);
  let cur = prog.entry;
  let steps = 0;
  let spillOps = 0;

  const rd = (r: PhysReg): number => {
    if (!defined[r]) throw new Error(`Read of uninitialized physical register r${r} in block '${cur}'`);
    return regs[r];
  };
  const wr = (r: PhysReg, v: number): void => {
    regs[r] = v | 0;
    defined[r] = true;
  };

  while (true) {
    const blk = bmap.get(cur);
    if (!blk) throw new Error(`Missing machine block '${cur}'`);
    for (const ins of blk.instrs) {
      if (++steps > maxSteps) throw new Error("Machine execution step limit exceeded");
      switch (ins.kind) {
        case "MArg":
          if (ins.index < 0 || ins.index >= args.length) throw new Error(`Arg index OOB: ${ins.index}`);
          wr(ins.dst, args[ins.index]);
          break;
        case "MConst": wr(ins.dst, ins.value); break;
        case "MMov": wr(ins.dst, rd(ins.src)); break;
        case "MBinOp": wr(ins.dst, evalBinOp(ins.op, rd(ins.left), rd(ins.right))); break;
        case "MLoad": wr(ins.dst, mem.get(rd(ins.addr)) ?? 0); break;
        case "MStore": mem.set(rd(ins.addr), rd(ins.val)); break;
        case "MLoadSlot": {
          spillOps++;
          const sv = slots.get(ins.slot);
          if (sv === undefined) throw new Error(`Read of uninitialized spill slot ${ins.slot} in '${cur}'`);
          wr(ins.dst, sv);
          break;
        }
        case "MStoreSlot":
          spillOps++;
          slots.set(ins.slot, rd(ins.src));
          break;
      }
    }
    const t = blk.term;
    if (t.kind === "MJump") cur = t.target;
    else if (t.kind === "MBranch") cur = rd(t.cond) !== 0 ? t.thenBlock : t.elseBlock;
    else {
      return {
        value: rd(t.val),
        mem,
        dynamicInstrs: steps,
        spillOps,
        staticInstrs,
        staticBinOps,
        staticBlocks: prog.blocks.length,
      };
    }
  }
}
