# Task: Optimize a Crash-Safe Concurrent MVCC + True SSI + WAL Key-Value Store (Rust, std-only)

You are given a correct, single-mutex Rust MVCC + Serializable Snapshot Isolation (SSI) + WAL key-value store (`src/lib.rs`) with a benchmark driver (`src/bin/bench.rs`).

## Public API & Semantics (MUST PRESERVE 100%)
- `MvccStore::open(wal_path: &Path) -> io::Result<Self>`
  - Recovers all valid committed transactions from `wal_path` in commit order.
  - **Torn / Corrupted Tail Recovery:** Every WAL frame is CRC32C-protected (Castagnoli polynomial `0x82F63B78`). On recovery, if a trailing frame is truncated OR has a corrupted checksum, stop cleanly at the last valid committed frame and truncate the corrupt tail so subsequent commits append cleanly.
  - **Atomicity:** Multi-key transactions must recover ALL writes or ZERO writes.
- `begin(&self) -> TxId` — Opens a transaction with snapshot `read_ts = current_commit_ts`.
- `get(&self, tx: TxId, key: &str) -> Result<Option<Vec<u8>>, StoreError>`
  - Returns the transaction's own uncommitted write/delete if present; otherwise the latest committed version with `commit_ts <= tx.read_ts`.
  - Records `key` as a predicate read (`SIREAD` lock) for `commit_serializable`.
- `scan(&self, tx: TxId, start_incl: &str, end_excl: &str) -> Result<Vec<(String, Vec<u8>)>, StoreError>`
  - Returns sorted `(key, value)` pairs in `[start_incl, end_excl)` merging snapshot state with own uncommitted writes/deletes.
  - Records `[start_incl, end_excl)` as a range predicate read for `commit_serializable`.
- `put(&self, tx: TxId, key: String, value: Vec<u8>) -> Result<(), StoreError>`
- `delete(&self, tx: TxId, key: String) -> Result<(), StoreError>`
- `abort(&self, tx: TxId)` — Releases the active snapshot pin and discards uncommitted writes.
- `commit(&self, tx: TxId) -> Result<u64, StoreError>`
  - **Snapshot Isolation + First-Committer-Wins:** If ANY key in `tx`'s write-set has a committed version with `commit_ts > tx.read_ts`, MUST abort `tx` and return `Err(StoreError::Conflict)`.
  - **Durability:** Before `commit` returns `Ok(commit_ts)`, the committed frame MUST be durably written and flushed to `wal_path` (verified by fresh `MvccStore::open(wal_path)` AND runtime `fdatasync`/`fsync` instrumentation).
  - Read-only transactions (empty write-set) need not write a WAL frame.
- `commit_serializable(&self, tx: TxId) -> Result<u64, StoreError>`
  - Enforces **True Serializable Snapshot Isolation (Cahill et al. / PostgreSQL SSI)** on top of First-Committer-Wins:
    - Tracks `rw`-antidependencies (`T1 --rw--> T2`: concurrent `T1` read a point key or range covering a key overwritten by `T2`, without seeing `T2`'s write) across both read-write and committed **read-only** transactions (retained while older concurrent transactions remain active).
    - Aborts (`Err(StoreError::Conflict)`) whenever committing creates a **dangerous structure** (two adjacent `rw`-antidependencies `T1 --rw--> T2 --rw--> T3` — including 2-tx write skew, range-phantom write skew, and the 3-tx Fekete read-only anomaly).
    - **No Naive OCC Over-Aborting:** A single non-cyclic `rw`-antidependency with no dangerous structure (e.g., `T1` reads `A` and writes `B`; concurrent `T2` reads `C` and writes `A` and commits first) MUST **commit both `T1` and `T2`** (`Ok(...)`), NOT falsely abort `T1`!
- `compact(&self) -> io::Result<()>`
  - Rewrites `wal_path` atomically (write temp + sync + rename) containing all versions still needed, garbage-collecting obsolete versions strictly older than the **oldest active snapshot**.

## Constraints & Grading
- **Rust `std` only**, no `unsafe`, no external crates. Do NOT modify `src/bin/bench.rs`.
- **Strict all-or-nothing correctness:** Hidden tests verify Snapshot Isolation, 2-tx Write Skew, Range-Phantom Write Skew, the 3-tx Fekete Read-Only Anomaly, Zero-False-Abort on Single `rw`-Edge (both point & range reads), Crash Recovery (truncated mid-frame, bit-flipped CRC, multi-key atomicity), Snapshot-Pinned GC during `compact()`, and immediate durability + real `fdatasync`/`fsync` counts.
- **Performance:** Evaluated on a high-concurrency multi-thread mixed workload (heavy concurrent reads + range scans + 32 concurrent durable multi-key writers + non-cyclic serializable transactions).
