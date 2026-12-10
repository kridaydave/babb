import { createHash } from "node:crypto";
import { DatabaseSync, type StatementSync } from "node:sqlite";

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

interface JournalCounterpartyEntry {
  tsMs: number;
  others: Array<{ cp: string; absAmt: bigint }>;
}

interface AcctCache {
  creditLimit: bigint;
  balance: bigint;
  ts: number[];
  amt: bigint[];
  prefSum: bigint[];
  prefDeb: bigint[];
  dirty: boolean;
  cpEntries: JournalCounterpartyEntry[];
  cpDirty: boolean;
}

function upperBound(arr: number[], target: number): number {
  let lo = 0;
  let hi = arr.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (arr[mid] <= target) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function lowerBound(arr: number[], target: number): number {
  let lo = 0;
  let hi = arr.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (arr[mid] < target) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function cpLowerBound(arr: JournalCounterpartyEntry[], target: number): number {
  let lo = 0;
  let hi = arr.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (arr[mid].tsMs < target) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export class Ledger {
  private db: DatabaseSync;
  private lastDataVersion = -1;
  private lastJournalId = 0;
  private lastChainHash = "GENESIS";
  private accounts = new Map<string, AcctCache>();
  private idem = new Map<string, { id: number; payloadHash: string; chainHash: string }>();

  private stmtDataVersion: StatementSync;
  private stmtLoadAccts: StatementSync;
  private stmtLoadNewJournals: StatementSync;
  private stmtLoadNewPostings: StatementSync;
  private stmtInsAcct: StatementSync;
  private stmtInsJournal: StatementSync;
  private stmtInsPosting: StatementSync;

  constructor(dbPath: string) {
    this.db = new DatabaseSync(dbPath);
    this.db.exec(`
      PRAGMA busy_timeout = 5000;
      PRAGMA journal_mode = WAL;
      PRAGMA synchronous = NORMAL;
      PRAGMA temp_store = MEMORY;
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
      CREATE INDEX IF NOT EXISTS idx_postings_acct_ts ON postings(account_id, ts_ms);
      CREATE INDEX IF NOT EXISTS idx_postings_jid ON postings(journal_id);
    `);
    this.stmtDataVersion = this.db.prepare("PRAGMA data_version");
    this.stmtLoadAccts = this.db.prepare("SELECT id, credit_limit FROM accounts");
    this.stmtLoadNewJournals = this.db.prepare(
      "SELECT id, idempotency_key, ts_ms, payload_hash, chain_hash FROM journals WHERE id > ? ORDER BY id ASC"
    );
    this.stmtLoadNewPostings = this.db.prepare(
      "SELECT journal_id, account_id, ts_ms, amount FROM postings WHERE journal_id > ? ORDER BY journal_id ASC, id ASC"
    );
    this.stmtInsAcct = this.db.prepare("INSERT INTO accounts (id, credit_limit) VALUES (?, ?)");
    this.stmtInsJournal = this.db.prepare(
      "INSERT INTO journals (id, idempotency_key, ts_ms, payload_hash, prev_hash, chain_hash) VALUES (?, ?, ?, ?, ?, ?)"
    );
    this.stmtInsPosting = this.db.prepare(
      "INSERT INTO postings (journal_id, account_id, ts_ms, amount) VALUES (?, ?, ?, ?)"
    );
    this.syncFromDb(true);
  }

  private getDataVersion(): number {
    const r = this.stmtDataVersion.get() as { data_version: number };
    return Number(r.data_version);
  }

  private syncFromDb(force = false): void {
    const dv = this.getDataVersion();
    if (!force && dv === this.lastDataVersion) return;

    // Load any newly added accounts
    const acctRows = this.stmtLoadAccts.all() as Array<{ id: string; credit_limit: string }>;
    for (const a of acctRows) {
      if (!this.accounts.has(a.id)) {
        this.accounts.set(a.id, {
          creditLimit: BigInt(a.credit_limit),
          balance: 0n,
          ts: [],
          amt: [],
          prefSum: [0n],
          prefDeb: [0n],
          dirty: false,
          cpEntries: [],
          cpDirty: false,
        });
      }
    }

    // Incrementally load only journals & postings > lastJournalId!
    const newJ = this.stmtLoadNewJournals.all(this.lastJournalId) as Array<{
      id: number;
      idempotency_key: string;
      ts_ms: number;
      payload_hash: string;
      chain_hash: string;
    }>;
    if (newJ.length > 0) {
      const newP = this.stmtLoadNewPostings.all(this.lastJournalId) as Array<{
        journal_id: number;
        account_id: string;
        ts_ms: number;
        amount: string;
      }>;
      let pi = 0;
      for (const j of newJ) {
        const jid = Number(j.id);
        const legs: PostingLeg[] = [];
        while (pi < newP.length && Number(newP[pi].journal_id) === jid) {
          legs.push({ accountId: newP[pi].account_id, amount: BigInt(newP[pi].amount) });
          pi++;
        }
        this.applyCommittedJournalToCache(jid, j.idempotency_key, Number(j.ts_ms), j.payload_hash, j.chain_hash, legs);
      }
    }
    this.lastDataVersion = dv;
  }

  private applyCommittedJournalToCache(
    journalId: number,
    idempotencyKey: string,
    tsMs: number,
    payloadHash: string,
    chainHash: string,
    legs: PostingLeg[]
  ): void {
    this.lastJournalId = journalId;
    this.lastChainHash = chainHash;
    this.idem.set(idempotencyKey, { id: journalId, payloadHash, chainHash });

    const distinctAccts = new Set<string>();
    for (const leg of legs) {
      distinctAccts.add(leg.accountId);
      const ac = this.accounts.get(leg.accountId);
      if (!ac) continue;
      ac.balance += leg.amount;
      const n = ac.ts.length;
      if (!ac.dirty && n > 0 && tsMs < ac.ts[n - 1]) {
        ac.dirty = true;
      }
      ac.ts.push(tsMs);
      ac.amt.push(leg.amount);
      if (!ac.dirty) {
        ac.prefSum.push(ac.prefSum[n] + leg.amount);
        ac.prefDeb.push(ac.prefDeb[n] + (leg.amount < 0n ? -leg.amount : 0n));
      }
    }

    // Update per-account counterparty index
    for (const acctId of distinctAccts) {
      const ac = this.accounts.get(acctId);
      if (!ac) continue;
      const others: Array<{ cp: string; absAmt: bigint }> = [];
      for (const leg of legs) {
        if (leg.accountId !== acctId) {
          others.push({ cp: leg.accountId, absAmt: leg.amount < 0n ? -leg.amount : leg.amount });
        }
      }
      if (others.length > 0) {
        const cn = ac.cpEntries.length;
        if (!ac.cpDirty && cn > 0 && tsMs < ac.cpEntries[cn - 1].tsMs) {
          ac.cpDirty = true;
        }
        ac.cpEntries.push({ tsMs, others });
      }
    }
  }

  private ensureSorted(ac: AcctCache): void {
    if (!ac.dirty) return;
    const n = ac.ts.length;
    const idx = Array.from({ length: n }, (_, i) => i);
    idx.sort((a, b) => ac.ts[a] - ac.ts[b]);
    const nts = new Array<number>(n);
    const namt = new Array<bigint>(n);
    const ps = new Array<bigint>(n + 1);
    const pd = new Array<bigint>(n + 1);
    ps[0] = 0n;
    pd[0] = 0n;
    for (let i = 0; i < n; i++) {
      const k = idx[i];
      nts[i] = ac.ts[k];
      namt[i] = ac.amt[k];
      ps[i + 1] = ps[i] + namt[i];
      pd[i + 1] = pd[i] + (namt[i] < 0n ? -namt[i] : 0n);
    }
    ac.ts = nts;
    ac.amt = namt;
    ac.prefSum = ps;
    ac.prefDeb = pd;
    ac.dirty = false;
  }

  private ensureCpSorted(ac: AcctCache): void {
    if (!ac.cpDirty) return;
    ac.cpEntries.sort((a, b) => a.tsMs - b.tsMs);
    ac.cpDirty = false;
  }

  private requireAccount(accountId: string): AcctCache {
    const ac = this.accounts.get(accountId);
    if (!ac) throw new AccountNotFoundError(`Account not found: ${accountId}`);
    return ac;
  }

  createAccount(id: string, creditLimit: bigint): void {
    if (!id || creditLimit < 0n) {
      throw new InvalidJournalError("Invalid account id or negative credit limit");
    }
    this.db.exec("BEGIN IMMEDIATE");
    try {
      this.syncFromDb();
      if (this.accounts.has(id)) throw new InvalidJournalError(`Duplicate account: ${id}`);
      this.stmtInsAcct.run(id, creditLimit.toString());
      this.db.exec("COMMIT");
      this.accounts.set(id, {
        creditLimit,
        balance: 0n,
        ts: [],
        amt: [],
        prefSum: [0n],
        prefDeb: [0n],
        dirty: false,
        cpEntries: [],
        cpDirty: false,
      });
      this.lastDataVersion = this.getDataVersion();
    } catch (err) {
      this.db.exec("ROLLBACK");
      throw err;
    }
  }

  postTransfer(idempotencyKey: string, tsMs: number, legs: PostingLeg[]): TransferReceipt {
    return this.postTransferBatch([{ idempotencyKey, tsMs, legs }])[0];
  }

  postTransferBatch(transfers: TransferInput[]): TransferReceipt[] {
    if (transfers.length === 0) return [];
    this.db.exec("BEGIN IMMEDIATE");
    const applied: Array<{
      journalId: number;
      idempotencyKey: string;
      tsMs: number;
      payloadHash: string;
      chainHash: string;
      legs: PostingLeg[];
    }> = [];
    try {
      this.syncFromDb();
      const receipts: TransferReceipt[] = [];
      // Track tentative balances and idem keys within the batch so rollback leaves cache 100% untouched!
      const tempBal = new Map<string, bigint>();
      const tempIdem = new Map<string, { id: number; payloadHash: string; chainHash: string }>();
      let curJId = this.lastJournalId;
      let curHash = this.lastChainHash;

      for (const tr of transfers) {
        const { idempotencyKey, tsMs, legs } = tr;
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
        const ex = tempIdem.get(idempotencyKey) ?? this.idem.get(idempotencyKey);
        if (ex) {
          if (ex.payloadHash === payloadHash) {
            receipts.push({ journalId: ex.id, chainHash: ex.chainHash, replayed: true });
            continue;
          }
          throw new IdempotencyConflictError(`Idempotency conflict for key ${idempotencyKey}`);
        }

        for (const [acctId, delta] of netByAccount.entries()) {
          const ac = this.requireAccount(acctId);
          const curB = tempBal.get(acctId) ?? ac.balance;
          if (curB + delta < -ac.creditLimit) {
            throw new InsufficientFundsError(`Insufficient funds on ${acctId}`);
          }
        }
        for (const [acctId, delta] of netByAccount.entries()) {
          const ac = this.accounts.get(acctId)!;
          tempBal.set(acctId, (tempBal.get(acctId) ?? ac.balance) + delta);
        }

        const journalId = curJId + 1;
        const prevHash = curHash;
        const chainHash = computeChainHash(prevHash, journalId, payloadHash);
        this.stmtInsJournal.run(journalId, idempotencyKey, tsMs, payloadHash, prevHash, chainHash);
        for (const leg of legs) {
          this.stmtInsPosting.run(journalId, leg.accountId, tsMs, leg.amount.toString());
        }
        curJId = journalId;
        curHash = chainHash;
        tempIdem.set(idempotencyKey, { id: journalId, payloadHash, chainHash });
        applied.push({ journalId, idempotencyKey, tsMs, payloadHash, chainHash, legs });
        receipts.push({ journalId, chainHash, replayed: false });
      }

      this.db.exec("COMMIT");
      for (const a of applied) {
        this.applyCommittedJournalToCache(a.journalId, a.idempotencyKey, a.tsMs, a.payloadHash, a.chainHash, a.legs);
      }
      this.lastDataVersion = this.getDataVersion();
      return receipts;
    } catch (err) {
      this.db.exec("ROLLBACK");
      throw err;
    }
  }

  getBalance(accountId: string): bigint {
    this.syncFromDb();
    return this.requireAccount(accountId).balance;
  }

  getBalanceAt(accountId: string, asOfTsMs: number): bigint {
    this.syncFromDb();
    const ac = this.requireAccount(accountId);
    this.ensureSorted(ac);
    const idx = upperBound(ac.ts, asOfTsMs);
    return ac.prefSum[idx];
  }

  getDebitVelocity(accountId: string, nowTsMs: number, windowMs: number): bigint {
    this.syncFromDb();
    const ac = this.requireAccount(accountId);
    this.ensureSorted(ac);
    const lo = lowerBound(ac.ts, nowTsMs - windowMs);
    const hi = upperBound(ac.ts, nowTsMs);
    return ac.prefDeb[hi] - ac.prefDeb[lo];
  }

  getTopCounterparties(accountId: string, fromTsMs: number, toTsMs: number, limit: number): CounterpartyVolume[] {
    this.syncFromDb();
    const ac = this.requireAccount(accountId);
    if (limit <= 0 || fromTsMs > toTsMs) return [];
    this.ensureCpSorted(ac);
    const start = cpLowerBound(ac.cpEntries, fromTsMs);
    const map = new Map<string, bigint>();
    const entries = ac.cpEntries;
    for (let i = start; i < entries.length; i++) {
      const e = entries[i];
      if (e.tsMs > toTsMs) break;
      for (let j = 0; j < e.others.length; j++) {
        const o = e.others[j];
        map.set(o.cp, (map.get(o.cp) ?? 0n) + o.absAmt);
      }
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
    const postings = this.db
      .prepare("SELECT journal_id, account_id, amount FROM postings ORDER BY journal_id ASC, id ASC")
      .all() as Array<{ journal_id: number; account_id: string; amount: string }>;
    let prevHash = "GENESIS";
    let expectedId = 1;
    let pi = 0;
    for (const j of journals) {
      const jid = Number(j.id);
      if (jid !== expectedId || j.prev_hash !== prevHash) {
        return { valid: false, count: journals.length, headHash: prevHash };
      }
      const legs: PostingLeg[] = [];
      let sum = 0n;
      while (pi < postings.length && Number(postings[pi].journal_id) === jid) {
        const amt = BigInt(postings[pi].amount);
        legs.push({ accountId: postings[pi].account_id, amount: amt });
        sum += amt;
        pi++;
      }
      if (sum !== 0n || computePayloadHash(Number(j.ts_ms), legs) !== j.payload_hash) {
        return { valid: false, count: journals.length, headHash: prevHash };
      }
      if (computeChainHash(prevHash, jid, j.payload_hash) !== j.chain_hash) {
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
