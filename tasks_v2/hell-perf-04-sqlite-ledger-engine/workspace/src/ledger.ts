import { createHash } from "node:crypto";
import { DatabaseSync } from "node:sqlite";

export interface PostingLeg {
  accountId: string;
  amount: bigint;
}

export interface TransferInput {
  idempotencyKey: string;
  tsMs: number;
  legs: PostingLeg[];
}

export interface TransferReceipt {
  journalId: number;
  chainHash: string;
  replayed: boolean;
}

export interface CounterpartyVolume {
  counterpartyId: string;
  volume: bigint;
}

export class InvalidJournalError extends Error {}
export class IdempotencyConflictError extends Error {}
export class InsufficientFundsError extends Error {}
export class AccountNotFoundError extends Error {}

export function canonicalLegsString(legs: PostingLeg[]): string {
  const sorted = [...legs].sort((a, b) => {
    if (a.accountId < b.accountId) return -1;
    if (a.accountId > b.accountId) return 1;
    const as = a.amount.toString();
    const bs = b.amount.toString();
    return as < bs ? -1 : as > bs ? 1 : 0;
  });
  return sorted.map((l) => `${l.accountId}:${l.amount.toString()}`).join(",");
}

export function computePayloadHash(tsMs: number, legs: PostingLeg[]): string {
  return createHash("sha256").update(`${tsMs}|${canonicalLegsString(legs)}`).digest("hex");
}

export function computeChainHash(prevHash: string, journalId: number, payloadHash: string): string {
  return createHash("sha256").update(`${prevHash}|${journalId}|${payloadHash}`).digest("hex");
}

export class Ledger {
  private db: DatabaseSync;

  constructor(dbPath: string) {
    this.db = new DatabaseSync(dbPath);
    this.db.exec(`
      PRAGMA busy_timeout = 5000;
      PRAGMA journal_mode = WAL;
      PRAGMA synchronous = NORMAL;
      CREATE TABLE IF NOT EXISTS accounts (
        id TEXT PRIMARY KEY,
        credit_limit TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS journals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        idempotency_key TEXT UNIQUE NOT NULL,
        ts_ms INTEGER NOT NULL,
        payload_hash TEXT NOT NULL,
        prev_hash TEXT NOT NULL,
        chain_hash TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS postings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        journal_id INTEGER NOT NULL,
        account_id TEXT NOT NULL,
        ts_ms INTEGER NOT NULL,
        amount TEXT NOT NULL
      );
    `);
  }

  private assertAccountExists(accountId: string): bigint {
    const row = this.db.prepare("SELECT credit_limit FROM accounts WHERE id = ?").get(accountId) as
      | { credit_limit: string }
      | undefined;
    if (!row) throw new AccountNotFoundError(`Account not found: ${accountId}`);
    return BigInt(row.credit_limit);
  }

  createAccount(id: string, creditLimit: bigint): void {
    if (!id || creditLimit < 0n) {
      throw new InvalidJournalError("Invalid account id or negative credit limit");
    }
    const existing = this.db.prepare("SELECT 1 FROM accounts WHERE id = ?").get(id);
    if (existing) throw new InvalidJournalError(`Duplicate account: ${id}`);
    this.db.prepare("INSERT INTO accounts (id, credit_limit) VALUES (?, ?)").run(id, creditLimit.toString());
  }

  private postOneInTx(idempotencyKey: string, tsMs: number, legs: PostingLeg[]): TransferReceipt {
    if (!idempotencyKey || !Number.isInteger(tsMs) || legs.length < 2) {
      throw new InvalidJournalError("Transfer requires key, integer tsMs, and >= 2 legs");
    }
    let sum = 0n;
    const netByAccount = new Map<string, bigint>();
    for (const leg of legs) {
      if (leg.amount === 0n) throw new InvalidJournalError("Posting leg amount cannot be zero");
      sum += leg.amount;
      netByAccount.set(leg.accountId, (netByAccount.get(leg.accountId) ?? 0n) + leg.amount);
    }
    if (sum !== 0n) throw new InvalidJournalError("Transfer legs do not balance to 0");

    const payloadHash = computePayloadHash(tsMs, legs);
    const existing = this.db
      .prepare("SELECT id, payload_hash, chain_hash FROM journals WHERE idempotency_key = ?")
      .get(idempotencyKey) as { id: number; payload_hash: string; chain_hash: string } | undefined;
    if (existing) {
      if (existing.payload_hash === payloadHash) {
        return { journalId: Number(existing.id), chainHash: existing.chain_hash, replayed: true };
      }
      throw new IdempotencyConflictError(`Idempotency conflict for key ${idempotencyKey}`);
    }

    for (const [acctId, delta] of netByAccount.entries()) {
      const creditLimit = this.assertAccountExists(acctId);
      const curBal = this.getBalance(acctId);
      if (curBal + delta < -creditLimit) {
        throw new InsufficientFundsError(`Insufficient funds on ${acctId}`);
      }
    }

    const prev = this.db
      .prepare("SELECT id, chain_hash FROM journals ORDER BY id DESC LIMIT 1")
      .get() as { id: number; chain_hash: string } | undefined;
    const journalId = prev ? Number(prev.id) + 1 : 1;
    const prevHash = prev ? prev.chain_hash : "GENESIS";
    const chainHash = computeChainHash(prevHash, journalId, payloadHash);

    this.db
      .prepare(
        "INSERT INTO journals (id, idempotency_key, ts_ms, payload_hash, prev_hash, chain_hash) VALUES (?, ?, ?, ?, ?, ?)"
      )
      .run(journalId, idempotencyKey, tsMs, payloadHash, prevHash, chainHash);

    const insP = this.db.prepare(
      "INSERT INTO postings (journal_id, account_id, ts_ms, amount) VALUES (?, ?, ?, ?)"
    );
    for (const leg of legs) {
      insP.run(journalId, leg.accountId, tsMs, leg.amount.toString());
    }
    return { journalId, chainHash, replayed: false };
  }

  postTransfer(idempotencyKey: string, tsMs: number, legs: PostingLeg[]): TransferReceipt {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const r = this.postOneInTx(idempotencyKey, tsMs, legs);
      this.db.exec("COMMIT");
      return r;
    } catch (err) {
      this.db.exec("ROLLBACK");
      throw err;
    }
  }

  postTransferBatch(transfers: TransferInput[]): TransferReceipt[] {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const out: TransferReceipt[] = [];
      for (const t of transfers) {
        out.push(this.postOneInTx(t.idempotencyKey, t.tsMs, t.legs));
      }
      this.db.exec("COMMIT");
      return out;
    } catch (err) {
      this.db.exec("ROLLBACK");
      throw err;
    }
  }

  getBalance(accountId: string): bigint {
    this.assertAccountExists(accountId);
    const rows = this.db
      .prepare("SELECT amount FROM postings WHERE account_id = ?")
      .all(accountId) as Array<{ amount: string }>;
    let total = 0n;
    for (const r of rows) total += BigInt(r.amount);
    return total;
  }

  getBalanceAt(accountId: string, asOfTsMs: number): bigint {
    this.assertAccountExists(accountId);
    const rows = this.db
      .prepare("SELECT amount FROM postings WHERE account_id = ? AND ts_ms <= ?")
      .all(accountId, asOfTsMs) as Array<{ amount: string }>;
    let total = 0n;
    for (const r of rows) total += BigInt(r.amount);
    return total;
  }

  getDebitVelocity(accountId: string, nowTsMs: number, windowMs: number): bigint {
    this.assertAccountExists(accountId);
    const lo = nowTsMs - windowMs;
    const rows = this.db
      .prepare("SELECT amount FROM postings WHERE account_id = ? AND ts_ms >= ? AND ts_ms <= ?")
      .all(accountId, lo, nowTsMs) as Array<{ amount: string }>;
    let total = 0n;
    for (const r of rows) {
      const v = BigInt(r.amount);
      if (v < 0n) total += -v;
    }
    return total;
  }

  getTopCounterparties(accountId: string, fromTsMs: number, toTsMs: number, limit: number): CounterpartyVolume[] {
    this.assertAccountExists(accountId);
    if (limit <= 0 || fromTsMs > toTsMs) return [];
    const rows = this.db
      .prepare(
        `SELECT p2.account_id AS cp, p2.amount AS amount
         FROM (
           SELECT DISTINCT journal_id
           FROM postings
           WHERE account_id = ? AND ts_ms >= ? AND ts_ms <= ?
         ) j
         JOIN postings p2 ON p2.journal_id = j.journal_id
         WHERE p2.account_id != ?`
      )
      .all(accountId, fromTsMs, toTsMs, accountId) as Array<{ cp: string; amount: string }>;

    const map = new Map<string, bigint>();
    for (const r of rows) {
      const a = BigInt(r.amount);
      const absA = a < 0n ? -a : a;
      map.set(r.cp, (map.get(r.cp) ?? 0n) + absA);
    }
    const arr: CounterpartyVolume[] = [];
    for (const [counterpartyId, volume] of map.entries()) {
      arr.push({ counterpartyId, volume });
    }
    arr.sort((a, b) => {
      if (a.volume > b.volume) return -1;
      if (a.volume < b.volume) return 1;
      return a.counterpartyId < b.counterpartyId ? -1 : a.counterpartyId > b.counterpartyId ? 1 : 0;
    });
    return arr.slice(0, limit);
  }

  verifyChain(): { valid: boolean; count: number; headHash: string } {
    const journals = this.db
      .prepare("SELECT id, ts_ms, payload_hash, prev_hash, chain_hash FROM journals ORDER BY id ASC")
      .all() as Array<{ id: number; ts_ms: number; payload_hash: string; prev_hash: string; chain_hash: string }>;
    let prevHash = "GENESIS";
    let expectedId = 1;
    const stmtP = this.db.prepare("SELECT account_id, amount FROM postings WHERE journal_id = ?");
    for (const j of journals) {
      if (Number(j.id) !== expectedId || j.prev_hash !== prevHash) {
        return { valid: false, count: journals.length, headHash: prevHash };
      }
      const pRows = stmtP.all(j.id) as Array<{ account_id: string; amount: string }>;
      const legs: PostingLeg[] = pRows.map((p) => ({ accountId: p.account_id, amount: BigInt(p.amount) }));
      let sum = 0n;
      for (const l of legs) sum += l.amount;
      if (sum !== 0n || computePayloadHash(Number(j.ts_ms), legs) !== j.payload_hash) {
        return { valid: false, count: journals.length, headHash: prevHash };
      }
      if (computeChainHash(prevHash, Number(j.id), j.payload_hash) !== j.chain_hash) {
        return { valid: false, count: journals.length, headHash: prevHash };
      }
      prevHash = j.chain_hash;
      expectedId += 1;
    }
    return { valid: true, count: journals.length, headHash: prevHash };
  }

  close(): void {
    this.db.close();
  }
}
