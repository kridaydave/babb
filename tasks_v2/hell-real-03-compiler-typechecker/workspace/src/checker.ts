import { parseProgram } from "./parser.ts";

export type ErrorCode =
  | "E_UNBOUND_VAR" | "E_TYPE_MISMATCH" | "E_INFINITE_TYPE" | "E_SKOLEM_ESCAPE"
  | "E_NON_EXHAUSTIVE" | "E_UNREACHABLE_ARM" | "E_OR_PAT_BINDINGS" | "E_UNKNOWN_CTOR"
  | "E_ARITY_MISMATCH" | "E_MISSING_FIELD" | "E_DUPLICATE_FIELD" | "E_DUPLICATE_BINDING"
  | "E_DUPLICATE_PAT_VAR" | "E_UNKNOWN_TYPE" | "E_PARSE";

export type CheckResult = { ok: true; type: string } | { ok: false; code: ErrorCode; message: string };

export function typecheck(source: string): CheckResult {
  try { parseProgram(source); } catch (e) { return { ok: false, code: "E_PARSE", message: String(e) }; }
  return { ok: false, code: "E_TYPE_MISMATCH", message: "not implemented" };
}
