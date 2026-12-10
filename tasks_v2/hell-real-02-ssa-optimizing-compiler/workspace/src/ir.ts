export type BinOpKind =
  | "add" | "sub" | "mul" | "div" | "mod"
  | "lt" | "le" | "eq" | "ne"
  | "and" | "or" | "xor";

export type IRInstr =
  | { kind: "Const"; dst: string; value: number }
  | { kind: "Copy"; dst: string; src: string }
  | { kind: "BinOp"; dst: string; op: BinOpKind; left: string; right: string }
  | { kind: "Load"; dst: string; addr: string }
  | { kind: "Store"; addr: string; val: string };

export type IRTerm =
  | { kind: "Jump"; target: string }
  | { kind: "Branch"; cond: string; thenBlock: string; elseBlock: string }
  | { kind: "Return"; val: string };

export interface IRBlock {
  id: string;
  instrs: IRInstr[];
  term: IRTerm;
}

export interface IRFunction {
  name: string;
  params: string[];
  entry: string;
  blocks: IRBlock[];
}

export type PhysReg = 0 | 1 | 2 | 3;

export type MInstr =
  | { kind: "MArg"; dst: PhysReg; index: number }
  | { kind: "MConst"; dst: PhysReg; value: number }
  | { kind: "MMov"; dst: PhysReg; src: PhysReg }
  | { kind: "MBinOp"; dst: PhysReg; op: BinOpKind; left: PhysReg; right: PhysReg }
  | { kind: "MLoad"; dst: PhysReg; addr: PhysReg }
  | { kind: "MStore"; addr: PhysReg; val: PhysReg }
  | { kind: "MLoadSlot"; dst: PhysReg; slot: number }
  | { kind: "MStoreSlot"; slot: number; src: PhysReg };

export type MTerm =
  | { kind: "MJump"; target: string }
  | { kind: "MBranch"; cond: PhysReg; thenBlock: string; elseBlock: string }
  | { kind: "MReturn"; val: PhysReg };

export interface MBlock {
  id: string;
  instrs: MInstr[];
  term: MTerm;
}

export interface MachineProgram {
  entry: string;
  blocks: MBlock[];
}
