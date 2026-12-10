export type TypeAnn =
  | { kind: "TName"; name: string; args: TypeAnn[] }
  | { kind: "TFun"; param: TypeAnn; ret: TypeAnn }
  | { kind: "TForall"; vars: string[]; body: TypeAnn }
  | { kind: "TRecord"; fields: Array<{ name: string; type: TypeAnn }>; tail?: string };

export interface CtorDecl {
  name: string;
  existentials: string[];
  params: TypeAnn[];
  returnArgs?: TypeAnn[];
}

export interface TypeDecl {
  name: string;
  typeParams: string[];
  ctors: CtorDecl[];
}

export type Pattern =
  | { kind: "PWild" }
  | { kind: "PVar"; name: string }
  | { kind: "PBool"; value: boolean }
  | { kind: "PInt"; value: number }
  | { kind: "PCtor"; name: string; args: Pattern[] }
  | { kind: "POr"; left: Pattern; right: Pattern };

export interface MatchArm {
  pattern: Pattern;
  guard?: Expr;
  body: Expr;
}

export type Expr =
  | { kind: "EInt"; value: number }
  | { kind: "EBool"; value: boolean }
  | { kind: "EStr"; value: string }
  | { kind: "EUnit" }
  | { kind: "EVar"; name: string }
  | { kind: "ECtor"; name: string; args: Expr[] }
  | { kind: "ELam"; param: string; paramAnn?: TypeAnn; body: Expr }
  | { kind: "EApp"; fn: Expr; arg: Expr }
  | { kind: "ELet"; name: string; ann?: TypeAnn; value: Expr; body: Expr }
  | { kind: "ELetRec"; bindings: Array<{ name: string; ann?: TypeAnn; value: Expr }>; body: Expr }
  | { kind: "EIf"; cond: Expr; thenBranch: Expr; elseBranch: Expr }
  | { kind: "EBin"; op: string; left: Expr; right: Expr }
  | { kind: "EUnary"; op: string; expr: Expr }
  | { kind: "ERecord"; fields: Array<{ name: string; value: Expr }> }
  | { kind: "ERecExtend"; base: Expr; field: string; value: Expr }
  | { kind: "ERecRestrict"; base: Expr; field: string }
  | { kind: "EField"; target: Expr; field: string }
  | { kind: "EMatch"; scrutinee: Expr; arms: MatchArm[] }
  | { kind: "ERef"; value: Expr }
  | { kind: "EDeref"; target: Expr }
  | { kind: "EAssign"; target: Expr; value: Expr }
  | { kind: "ESeq"; first: Expr; second: Expr }
  | { kind: "EAnn"; expr: Expr; ann: TypeAnn };

export interface Program {
  decls: TypeDecl[];
  expr: Expr;
}
