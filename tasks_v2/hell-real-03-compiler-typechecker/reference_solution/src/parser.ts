import type { CtorDecl, Expr, MatchArm, Pattern, Program, TypeAnn, TypeDecl } from "./ast.ts";

interface Tok { kind: string; text: string; pos: number; }

const KEYWORDS = new Set([
  "type", "let", "rec", "and", "in", "fn", "if", "then", "else",
  "match", "when", "true", "false", "ref", "deref", "assign",
  "forall", "with", "without",
]);

export class ParseError extends Error {}

function tokenize(src: string): Tok[] {
  const toks: Tok[] = [];
  let i = 0;
  const n = src.length;
  while (i < n) {
    const ch = src[i];
    if (ch === " " || ch === "\t" || ch === "\n" || ch === "\r") { i++; continue; }
    if (ch === "/" && src[i + 1] === "/") { while (i < n && src[i] !== "\n") i++; continue; }
    const two = src.slice(i, i + 2);
    if (["=>", "->", "==", "!=", "<=", ">=", "&&", "||", ":="].includes(two)) {
      toks.push({ kind: two, text: two, pos: i }); i += 2; continue;
    }
    if ("(){}[],;:.|+-*<>!=".includes(ch)) {
      toks.push({ kind: ch, text: ch, pos: i }); i++; continue;
    }
    if (ch === '"') {
      const start = i++; let s = "";
      while (i < n && src[i] !== '"') {
        if (src[i] === "\\" && i + 1 < n) { i++; s += src[i++]; } else { s += src[i++]; }
      }
      if (i >= n) throw new ParseError(`Unterminated string at ${start}`);
      i++; toks.push({ kind: "STR", text: s, pos: start }); continue;
    }
    if (ch >= "0" && ch <= "9") {
      const start = i; while (i < n && src[i] >= "0" && src[i] <= "9") i++;
      toks.push({ kind: "INT", text: src.slice(start, i), pos: start }); continue;
    }
    if ((ch >= "a" && ch <= "z") || (ch >= "A" && ch <= "Z") || ch === "_") {
      const start = i;
      while (i < n && ((src[i] >= "a" && src[i] <= "z") || (src[i] >= "A" && src[i] <= "Z") || (src[i] >= "0" && src[i] <= "9") || src[i] === "_")) i++;
      const text = src.slice(start, i);
      if (KEYWORDS.has(text)) toks.push({ kind: text, text, pos: start });
      else if (text === "_") toks.push({ kind: "_", text, pos: start });
      else if (text[0] >= "A" && text[0] <= "Z") toks.push({ kind: "UID", text, pos: start });
      else toks.push({ kind: "LID", text, pos: start });
      continue;
    }
    throw new ParseError(`Unexpected char '${ch}' at ${i}`);
  }
  toks.push({ kind: "EOF", text: "", pos: n });
  return toks;
}

class Parser {
  private toks: Tok[];
  private pos = 0;
  constructor(src: string) { this.toks = tokenize(src); }
  private peek(off = 0): Tok { return this.toks[Math.min(this.pos + off, this.toks.length - 1)]; }
  private eat(kind: string): Tok {
    const t = this.peek();
    if (t.kind !== kind) throw new ParseError(`Expected '${kind}', got '${t.kind}' ('${t.text}') at ${t.pos}`);
    this.pos++; return t;
  }
  private tryEat(kind: string): boolean { if (this.peek().kind === kind) { this.pos++; return true; } return false; }

  parseProgram(): Program {
    const decls: TypeDecl[] = [];
    while (this.peek().kind === "type") decls.push(this.parseTypeDecl());
    const expr = this.parseSeq();
    this.eat("EOF");
    return { decls, expr };
  }

  private parseTypeDecl(): TypeDecl {
    this.eat("type");
    const name = this.eat("UID").text;
    const typeParams: string[] = [];
    if (this.tryEat("<")) {
      do {
        const tp = this.peek();
        if (tp.kind === "UID" || tp.kind === "LID") { this.pos++; typeParams.push(tp.text); }
        else throw new ParseError(`Expected type param at ${tp.pos}`);
      } while (this.tryEat(","));
      this.eat(">");
    }
    this.eat("=");
    this.tryEat("|");
    const ctors: CtorDecl[] = [];
    do {
      const existentials: string[] = [];
      if (this.tryEat("forall")) {
        while (this.peek().kind === "UID" || this.peek().kind === "LID") {
          existentials.push(this.peek().text);
          this.pos++;
        }
        this.eat(".");
      }
      const cname = this.eat("UID").text;
      const params: TypeAnn[] = [];
      if (this.tryEat("(")) {
        if (this.peek().kind !== ")") {
          do { params.push(this.parseTypeAnn()); } while (this.tryEat(","));
        }
        this.eat(")");
      }
      let returnArgs: TypeAnn[] | undefined;
      if (this.tryEat(":")) {
        const rname = this.eat("UID").text;
        if (rname !== name) throw new ParseError(`GADT ctor '${cname}' must return '${name}', got '${rname}'`);
        returnArgs = [];
        if (this.tryEat("<")) {
          do { returnArgs.push(this.parseTypeAnn()); } while (this.tryEat(","));
          this.eat(">");
        }
      }
      ctors.push({ name: cname, existentials, params, returnArgs });
    } while (this.tryEat("|"));
    this.tryEat(";");
    return { name, typeParams, ctors };
  }

  private parseTypeAnn(): TypeAnn {
    if (this.tryEat("forall")) {
      const vars: string[] = [];
      while (this.peek().kind === "LID" || this.peek().kind === "UID") {
        vars.push(this.peek().text); this.pos++;
      }
      if (vars.length === 0) throw new ParseError("forall requires >= 1 var");
      this.eat(".");
      return { kind: "TForall", vars, body: this.parseTypeAnn() };
    }
    let left = this.parseTypeAtom();
    if (this.tryEat("->")) {
      left = { kind: "TFun", param: left, ret: this.parseTypeAnn() };
    }
    return left;
  }

  private parseTypeAtom(): TypeAnn {
    if (this.tryEat("(")) { const inner = this.parseTypeAnn(); this.eat(")"); return inner; }
    if (this.tryEat("{")) {
      const fields: Array<{ name: string; type: TypeAnn }> = [];
      let tail: string | undefined;
      if (this.peek().kind !== "}") {
        do {
          const fname = this.eat("LID").text; this.eat(":");
          fields.push({ name: fname, type: this.parseTypeAnn() });
        } while (this.tryEat(","));
        if (this.tryEat("|")) tail = this.eat("LID").text;
      }
      this.eat("}");
      return { kind: "TRecord", fields, tail };
    }
    const t = this.peek();
    if (t.kind === "UID" || t.kind === "LID") {
      this.pos++;
      const args: TypeAnn[] = [];
      if (this.tryEat("<")) {
        do { args.push(this.parseTypeAnn()); } while (this.tryEat(","));
        this.eat(">");
      }
      return { kind: "TName", name: t.text, args };
    }
    throw new ParseError(`Expected type at ${t.pos}, got ${t.kind}`);
  }

  private parseSeq(): Expr {
    let e = this.parseExpr();
    while (this.tryEat(";")) e = { kind: "ESeq", first: e, second: this.parseExpr() };
    return e;
  }

  private parseExpr(): Expr {
    const k = this.peek().kind;
    if (k === "let") return this.parseLet();
    if (k === "fn") return this.parseLam();
    if (k === "if") return this.parseIf();
    if (k === "match") return this.parseMatch();
    return this.parseOr();
  }

  private parseLet(): Expr {
    this.eat("let");
    if (this.tryEat("rec")) {
      const bindings: Array<{ name: string; ann?: TypeAnn; value: Expr }> = [];
      do {
        const name = this.eat("LID").text;
        let ann: TypeAnn | undefined;
        if (this.tryEat(":")) ann = this.parseTypeAnn();
        this.eat("=");
        bindings.push({ name, ann, value: this.parseExpr() });
      } while (this.tryEat("and"));
      this.eat("in");
      return { kind: "ELetRec", bindings, body: this.parseSeq() };
    }
    const name = this.eat("LID").text;
    let ann: TypeAnn | undefined;
    if (this.tryEat(":")) ann = this.parseTypeAnn();
    this.eat("=");
    const value = this.parseExpr(); this.eat("in");
    return { kind: "ELet", name, ann, value, body: this.parseSeq() };
  }

  private parseLam(): Expr {
    this.eat("fn");
    let param: string;
    let paramAnn: TypeAnn | undefined;
    if (this.tryEat("(")) {
      param = this.eat("LID").text;
      if (this.tryEat(":")) paramAnn = this.parseTypeAnn();
      this.eat(")");
    } else {
      param = this.eat("LID").text;
      if (this.tryEat(":")) paramAnn = this.parseTypeAnn();
    }
    this.eat("=>");
    return { kind: "ELam", param, paramAnn, body: this.parseExpr() };
  }

  private parseIf(): Expr {
    this.eat("if"); const cond = this.parseExpr();
    this.eat("then"); const thenBranch = this.parseExpr();
    this.eat("else"); const elseBranch = this.parseExpr();
    return { kind: "EIf", cond, thenBranch, elseBranch };
  }

  private parseMatch(): Expr {
    this.eat("match"); const scrutinee = this.parseExpr(); this.eat("{");
    const arms: MatchArm[] = [];
    while (this.peek().kind !== "}") {
      const pattern = this.parseOrPattern();
      let guard: Expr | undefined;
      if (this.tryEat("when")) guard = this.parseExpr();
      this.eat("=>");
      const body = this.parseSeq();
      arms.push({ pattern, guard, body });
      if (!this.tryEat(",")) break;
      if (this.peek().kind === "}") break;
    }
    this.eat("}");
    return { kind: "EMatch", scrutinee, arms };
  }

  private parseOrPattern(): Pattern {
    let p = this.parseAtomPattern();
    while (this.tryEat("|")) p = { kind: "POr", left: p, right: this.parseAtomPattern() };
    return p;
  }

  private parseAtomPattern(): Pattern {
    const t = this.peek();
    if (t.kind === "(") { this.pos++; const inner = this.parseOrPattern(); this.eat(")"); return inner; }
    if (t.kind === "_") { this.pos++; return { kind: "PWild" }; }
    if (t.kind === "true" || t.kind === "false") { this.pos++; return { kind: "PBool", value: t.kind === "true" }; }
    if (t.kind === "INT") { this.pos++; return { kind: "PInt", value: Number(t.text) }; }
    if (t.kind === "-" && this.peek(1).kind === "INT") { this.pos++; return { kind: "PInt", value: -Number(this.eat("INT").text) }; }
    if (t.kind === "LID") { this.pos++; return { kind: "PVar", name: t.text }; }
    if (t.kind === "UID") {
      this.pos++; const args: Pattern[] = [];
      if (this.tryEat("(")) {
        if (this.peek().kind !== ")") { do { args.push(this.parseOrPattern()); } while (this.tryEat(",")); }
        this.eat(")");
      }
      return { kind: "PCtor", name: t.text, args };
    }
    throw new ParseError(`Expected pattern at ${t.pos}, got ${t.kind}`);
  }

  private parseOr(): Expr { let e = this.parseAnd(); while (this.tryEat("||")) e = { kind: "EBin", op: "||", left: e, right: this.parseAnd() }; return e; }
  private parseAnd(): Expr { let e = this.parseCmp(); while (this.tryEat("&&")) e = { kind: "EBin", op: "&&", left: e, right: this.parseCmp() }; return e; }
  private parseCmp(): Expr {
    let e = this.parseAdd();
    while (["==", "!=", "<", "<=", ">", ">="].includes(this.peek().kind)) {
      const op = this.peek().kind; this.pos++; e = { kind: "EBin", op, left: e, right: this.parseAdd() };
    }
    return e;
  }
  private parseAdd(): Expr {
    let e = this.parseMul();
    while (this.peek().kind === "+" || this.peek().kind === "-") {
      const op = this.peek().kind; this.pos++; e = { kind: "EBin", op, left: e, right: this.parseMul() };
    }
    return e;
  }
  private parseMul(): Expr { let e = this.parseUnary(); while (this.tryEat("*")) e = { kind: "EBin", op: "*", left: e, right: this.parseUnary() }; return e; }
  private parseUnary(): Expr {
    if (this.tryEat("!")) return { kind: "EUnary", op: "!", expr: this.parseUnary() };
    if (this.tryEat("-")) return { kind: "EUnary", op: "-", expr: this.parseUnary() };
    return this.parsePostfix();
  }
  private parsePostfix(): Expr {
    let e = this.parseAtom();
    while (true) {
      if (this.tryEat(".")) { e = { kind: "EField", target: e, field: this.eat("LID").text }; }
      else if (this.tryEat("(")) {
        if (this.tryEat(")")) { e = { kind: "EApp", fn: e, arg: { kind: "EUnit" } }; }
        else {
          const args: Expr[] = [];
          do { args.push(this.parseSeq()); } while (this.tryEat(","));
          this.eat(")");
          for (const a of args) e = { kind: "EApp", fn: e, arg: a };
        }
      } else break;
    }
    return e;
  }

  private parseAtom(): Expr {
    const t = this.peek();
    if (t.kind === "INT") { this.pos++; return { kind: "EInt", value: Number(t.text) }; }
    if (t.kind === "true" || t.kind === "false") { this.pos++; return { kind: "EBool", value: t.kind === "true" }; }
    if (t.kind === "STR") { this.pos++; return { kind: "EStr", value: t.text }; }
    if (t.kind === "ref") { this.pos++; this.eat("("); const value = this.parseSeq(); this.eat(")"); return { kind: "ERef", value }; }
    if (t.kind === "deref") { this.pos++; this.eat("("); const target = this.parseSeq(); this.eat(")"); return { kind: "EDeref", target }; }
    if (t.kind === "assign") { this.pos++; this.eat("("); const target = this.parseSeq(); this.eat(","); const value = this.parseSeq(); this.eat(")"); return { kind: "EAssign", target, value }; }
    if (t.kind === "LID") { this.pos++; return { kind: "EVar", name: t.text }; }
    if (t.kind === "UID") {
      this.pos++; const args: Expr[] = [];
      if (this.tryEat("(")) {
        if (this.peek().kind !== ")") { do { args.push(this.parseSeq()); } while (this.tryEat(",")); }
        this.eat(")");
      }
      return { kind: "ECtor", name: t.text, args };
    }
    if (t.kind === "(") {
      this.pos++;
      if (this.tryEat(")")) return { kind: "EUnit" };
      const inner = this.parseSeq();
      if (this.tryEat(":")) { const ann = this.parseTypeAnn(); this.eat(")"); return { kind: "EAnn", expr: inner, ann }; }
      this.eat(")"); return inner;
    }
    if (t.kind === "{") {
      this.pos++;
      if (this.tryEat("}")) return { kind: "ERecord", fields: [] };
      if (this.peek().kind === "LID" && this.peek(1).kind === ":") {
        const fields: Array<{ name: string; value: Expr }> = [];
        do {
          const fname = this.eat("LID").text; this.eat(":");
          fields.push({ name: fname, value: this.parseExpr() });
        } while (this.tryEat(","));
        this.eat("}");
        return { kind: "ERecord", fields };
      }
      const b = this.parseExpr();
      if (this.tryEat("with")) {
        const field = this.eat("LID").text; this.eat("=");
        const value = this.parseExpr(); this.eat("}");
        return { kind: "ERecExtend", base: b, field, value };
      }
      if (this.tryEat("without")) {
        const field = this.eat("LID").text; this.eat("}");
        return { kind: "ERecRestrict", base: b, field };
      }
      throw new ParseError(`Expected 'with' or 'without' at ${this.peek().pos}`);
    }
    throw new ParseError(`Unexpected token '${t.kind}' ('${t.text}') at ${t.pos}`);
  }
}

export function parseProgram(src: string): Program { return new Parser(src).parseProgram(); }
