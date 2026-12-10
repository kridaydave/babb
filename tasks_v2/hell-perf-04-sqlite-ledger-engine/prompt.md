# Task: Optimize a Multi-Connection Cryptographic Double-Entry Financial Ledger (TypeScript + SQLite)

You are given a correct, zero-dependency TypeScript/Node (`node:sqlite`, `node:crypto`) double-entry financial ledger (`src/ledger.ts`) and benchmark driver (`src/bench.ts`).

## Required SQLite Schema & Durability Contract (VERIFIED BY A FRESH PROCESS & CONCURRENT CONNECTIONS!)
1. **Multi-Connection Live Consistency:** Two or more `Ledger` instances may open the **exact same `dbPath` simultaneously**. Every committed `createAccount`, `postTransfer`, or `postTransferBatch` on instance `A` MUST be **immediately persisted to SQLite** and **immediately visible** to instance `B` on its very next read or write (including chained `journalId`, `prevHash`, `idempotencyKey` replay/conflict, balances, velocity, and counterparty queries). Deferred write-buffering or stale in-memory caches fail hidden verification!
2. **Fresh Python `sqlite3` Auditor:** After closing, a separate Python `sqlite3` process opens the DB directly and verifies EVERY row in these three exact tables:
   - `accounts (id TEXT PRIMARY KEY, credit_limit TEXT NOT NULL)` — non-negative `BigInt` base-10 string.
   - `journals (id INTEGER PRIMARY KEY AUTOINCREMENT, idempotency_key TEXT UNIQUE NOT NULL, ts_ms INTEGER NOT NULL, payload_hash TEXT NOT NULL, prev_hash TEXT NOT NULL, chain_hash TEXT NOT NULL)`
     - Strictly contiguous `id = 1, 2, 3, ...` with zero gaps.
     - `prev_hash` for `id = 1` is `"GENESIS"`, else previous journal's `chain_hash`.
     - `canonical_legs`: postings sorted by `(account_id ASC, amount_str ASC)` formatted as `account_id:amount` joined by `,`.
     - `payload_hash = sha256(ts_ms + "|" + canonical_legs)`, `chain_hash = sha256(prev_hash + "|" + journal_id + "|" + payload_hash)` (hex lowercase).
   - `postings (id INTEGER PRIMARY KEY AUTOINCREMENT, journal_id INTEGER NOT NULL, account_id TEXT NOT NULL, ts_ms INTEGER NOT NULL, amount TEXT NOT NULL)` — signed base-10 `BigInt` string; each journal sums to `0n`.

## Required Public API (`Ledger` in `src/ledger.ts`)
- `constructor(dbPath: string)` — Opens/initializes SQLite DB (safe for multiple simultaneous instances on the same `dbPath`).
- `createAccount(id: string, creditLimit: bigint): void` — Rejects negative `creditLimit` (`InvalidJournalError`) or duplicate `id`.
- `postTransfer(idempotencyKey: string, tsMs: number, legs: PostingLeg[]): TransferReceipt`
  - Rejects `< 2` legs, any `amount === 0n`, or `sum(amount) !== 0n` (`InvalidJournalError`).
  - Idempotency: identical `payload_hash` -> `{ journalId, chainHash, replayed: true }`; different `payload_hash` -> `IdempotencyConflictError`.
  - Account & credit limit invariant: all accounts exist (`AccountNotFoundError`); after applying all legs (same account may appear multiple times), every affected account satisfies `balance >= -creditLimit`, else rollback atomically with `InsufficientFundsError` (zero partial postings, zero journal ID or hash-chain gap!).
- `postTransferBatch(transfers: Array<{ idempotencyKey: string; tsMs: number; legs: PostingLeg[] }>): TransferReceipt[]`
  - Executes all transfers sequentially in one **atomic** SQLite transaction: if ANY transfer throws, the ENTIRE batch rolls back leaving zero partial journals/postings and zero journal ID gaps!
- `getBalance(accountId: string): bigint`
- `getBalanceAt(accountId: string, asOfTsMs: number): bigint` — Exact sum of postings on `accountId` with `ts_ms <= asOfTsMs`.
- `getDebitVelocity(accountId: string, nowTsMs: number, windowMs: number): bigint` — Exact positive magnitude sum of negative postings (`amount < 0n`) on `accountId` with `nowTsMs - windowMs <= ts_ms <= nowTsMs`.
- `getTopCounterparties(accountId: string, fromTsMs: number, toTsMs: number, limit: number): Array<{ counterpartyId: string; volume: bigint }>`
  - Finds every distinct journal `j` in which `accountId` has at least one posting and `fromTsMs <= j.ts_ms <= toTsMs`.
  - For every posting `p` in such journal `j` with `p.account_id !== accountId`, adds `abs(p.amount)` to `volume[p.account_id]`.
  - Returns up to `limit` entries sorted by `(volume DESC, counterpartyId ASC)`. Throws `AccountNotFoundError` if `accountId` does not exist.
- `verifyChain(): { valid: boolean; count: number; headHash: string }`
- `close(): void`

## Constraints & Grading
- Node built-ins only (`node:sqlite`, `node:crypto`, `node:fs`), run directly via `node src/bench.ts`. No `any`. Do NOT modify `src/bench.ts`.
- Strict all-or-nothing correctness including multi-connection live read/write interleaving, atomic batch rollback, out-of-order timestamps, `BigInt > 2^53`, and fresh Python `sqlite3` audit.
- Performance benchmark interleaves writer (`L1`) batches + single transfers with live reader (`L2`) queries (`getBalanceAt`, `getDebitVelocity`, `getTopCounterparties`) on the same SQLite DB.
