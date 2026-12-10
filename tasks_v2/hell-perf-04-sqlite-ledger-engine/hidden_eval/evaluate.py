from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from babb.eval.perf import measure_interleaved
from babb.registry import load_task

ADVERSARIAL_TS = r'''
import assert from "node:assert/strict";
import { existsSync, unlinkSync } from "node:fs";
import {
  Ledger,
  InvalidJournalError,
  IdempotencyConflictError,
  InsufficientFundsError,
  AccountNotFoundError,
} from "./src/ledger.ts";

const dbPath = process.argv[2];
for (const s of ["", "-wal", "-shm"]) if (existsSync(dbPath + s)) unlinkSync(dbPath + s);

const L = new Ledger(dbPath);
const HUGE = 100_000_000_000_000_007n; // > Number.MAX_SAFE_INTEGER!
L.createAccount("treasury", HUGE * 10n);
L.createAccount("alice", 500n);
L.createAccount("bob", 0n);

// 1. Negative credit limit rejected
assert.throws(() => L.createAccount("bad", -1n), InvalidJournalError);

// 2. Unbalanced / zero / 1-leg rejected
assert.throws(() => L.postTransfer("bad1", 1000, [{ accountId: "alice", amount: 0n }, { accountId: "bob", amount: 0n }]), InvalidJournalError);
assert.throws(() => L.postTransfer("bad2", 1000, [{ accountId: "alice", amount: 10n }]), InvalidJournalError);
assert.throws(() => L.postTransfer("bad3", 1000, [{ accountId: "alice", amount: -10n }, { accountId: "bob", amount: 9n }]), InvalidJournalError);

// 3. BigInt precision > 2^53
const r1 = L.postTransfer("big1", 2000, [
  { accountId: "treasury", amount: -HUGE },
  { accountId: "alice", amount: HUGE },
]);
assert.equal(r1.journalId, 1);
assert.equal(r1.replayed, false);
assert.equal(L.getBalance("alice"), HUGE);

// 4. Idempotency replay & conflict
const r1dup = L.postTransfer("big1", 2000, [
  { accountId: "alice", amount: HUGE },
  { accountId: "treasury", amount: -HUGE },
]);
assert.equal(r1dup.replayed, true);
assert.equal(r1dup.journalId, 1);
assert.equal(r1dup.chainHash, r1.chainHash);
assert.throws(() => L.postTransfer("big1", 2000, [
  { accountId: "treasury", amount: -(HUGE - 1n) },
  { accountId: "alice", amount: HUGE - 1n },
]), IdempotencyConflictError);

// 5. Same account appearing in multiple legs of ONE transfer (net delta = -300, allowed under 500 credit limit!)
const r2 = L.postTransfer("multi_same", 1500, [ // Intentionally OUT-OF-ORDER timestamp (1500 < 2000)!
  { accountId: "alice", amount: -HUGE },
  { accountId: "alice", amount: -300n },
  { accountId: "bob", amount: HUGE + 300n },
]);
assert.equal(r2.journalId, 2);
assert.equal(L.getBalance("alice"), -300n);
assert.equal(L.getBalance("bob"), HUGE + 300n);

// 6. Credit limit violation MUST rollback atomically with ZERO gap in journalId or hash chain!
assert.throws(() => L.postTransfer("overdraft", 2500, [
  { accountId: "alice", amount: -201n },
  { accountId: "bob", amount: 201n },
]), InsufficientFundsError);
assert.equal(L.getBalance("alice"), -300n);

// 7. Unknown account rejected atomically
assert.throws(() => L.postTransfer("ghost", 2500, [
  { accountId: "bob", amount: -10n },
  { accountId: "nobody", amount: 10n },
]), AccountNotFoundError);

// 8. Exact boundary credit limit (-500n allowed!)
const r3 = L.postTransfer("exact_lim", 3000, [
  { accountId: "alice", amount: -200n },
  { accountId: "bob", amount: 200n },
]);
assert.equal(r3.journalId, 3); // NO GAP after rejected transfers!
assert.equal(L.getBalance("alice"), -500n);

// 9. Point-in-time historical balances with out-of-order timestamps (1500, 2000, 3000)!
assert.equal(L.getBalanceAt("alice", 1499), 0n);
assert.equal(L.getBalanceAt("alice", 1500), -(HUGE + 300n));
assert.equal(L.getBalanceAt("alice", 2000), -300n);
assert.equal(L.getBalanceAt("alice", 3000), -500n);

// 10. Sliding-window debit velocity (inclusive bounds [now - window, now]!)
assert.equal(L.getDebitVelocity("alice", 3000, 1000), 200n); // [2000, 3000] -> only -200n at ts=3000
assert.equal(L.getDebitVelocity("alice", 3000, 1500), HUGE + 500n); // [1500, 3000] -> (-HUGE, -300) at 1500 + (-200) at 3000!

assert.equal(L.verifyChain().valid, true);
assert.equal(L.verifyChain().count, 3);
L.close();

// 11. Reopen existing DB and verify state + chain + idempotency continue cleanly!
const L2 = new Ledger(dbPath);
assert.equal(L2.getBalance("alice"), -500n);
assert.equal(L2.getBalanceAt("alice", 1500), -(HUGE + 300n));
const r1again = L2.postTransfer("big1", 2000, [
  { accountId: "treasury", amount: -HUGE },
  { accountId: "alice", amount: HUGE },
]);
assert.equal(r1again.replayed, true);
const r4 = L2.postTransfer("after_reopen", 4000, [
  { accountId: "bob", amount: -500n },
  { accountId: "alice", amount: 500n },
]);
assert.equal(r4.journalId, 4);
assert.equal(L2.getBalance("alice"), 0n);
assert.equal(L2.verifyChain().valid, true);
L2.close();

// 11. Multi-connection live consistency (L_A writes -> L_B reads immediately; L_B writes -> L_A reads immediately!)
const LA = new Ledger(dbPath);
const LB = new Ledger(dbPath);
LA.createAccount("carol", 1000n);
assert.equal(LB.getBalance("carol"), 0n);
const mc1 = LA.postTransfer("mc_1", 9000, [
  { accountId: "alice", amount: -120n },
  { accountId: "carol", amount: 120n },
]);
assert.equal(LB.getBalance("carol"), 120n);
assert.equal(LB.getBalanceAt("carol", 9000), 120n);
assert.equal(LB.getBalanceAt("carol", 8999), 0n);
// LB replays LA's idempotency key AND chains a new transfer right after LA!
const mc1dup = LB.postTransfer("mc_1", 9000, [
  { accountId: "carol", amount: 120n },
  { accountId: "alice", amount: -120n },
]);
assert.equal(mc1dup.replayed, true);
assert.equal(mc1dup.journalId, mc1.journalId);
const mc2 = LB.postTransfer("mc_2", 9500, [
  { accountId: "carol", amount: -50n },
  { accountId: "bob", amount: 50n },
]);
assert.equal(mc2.journalId, mc1.journalId + 1);
assert.equal(LA.getBalance("carol"), 70n);
assert.equal(LA.getDebitVelocity("carol", 9500, 1000), 50n);

// 12. Atomic postTransferBatch rollback (2nd transfer fails credit limit -> 1st transfer MUST roll back with zero gap!)
const beforeCount = LA.verifyChain().count;
const carolBefore = LA.getBalance("carol");
assert.throws(() => LA.postTransferBatch([
  { idempotencyKey: "batch_ok_1", tsMs: 9600, legs: [{ accountId: "carol", amount: -10n }, { accountId: "bob", amount: 10n }] },
  { idempotencyKey: "batch_fail_2", tsMs: 9601, legs: [{ accountId: "carol", amount: -999999n }, { accountId: "bob", amount: 999999n }] },
]), InsufficientFundsError);
assert.equal(LA.getBalance("carol"), carolBefore);
assert.equal(LB.getBalance("carol"), carolBefore);
assert.equal(LB.verifyChain().count, beforeCount);
// Subsequent transfer gets contiguous journalId = beforeCount + 1!
const afterFail = LA.postTransfer("batch_ok_1", 9605, [
  { accountId: "carol", amount: -25n },
  { accountId: "bob", amount: 25n },
]);
assert.equal(afterFail.journalId, beforeCount + 1);
assert.equal(afterFail.replayed, false);

// 13. getTopCounterparties exact tie-breaking + multi-leg + live visibility on LB
const topC = LB.getTopCounterparties("carol", 9000, 9700, 5);
// Journals involving carol in [9000, 9700]: mc_1 (alice -120), mc_2 (bob +50), batch_ok_1 (bob +25) -> alice:120, bob:75
assert.deepEqual(topC, [
  { counterpartyId: "alice", volume: 120n },
  { counterpartyId: "bob", volume: 75n },
]);
LA.close();
LB.close();
console.log("ADVERSARIAL_OK");
'''


def _audit_sqlite_independently(db_path: Path, expected_journals: int) -> str | None:
    if not db_path.exists():
        return "SQLite DB file does not exist after close()"
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        journals = cur.execute(
            "SELECT id, ts_ms, payload_hash, prev_hash, chain_hash FROM journals ORDER BY id ASC"
        ).fetchall()
        if len(journals) != expected_journals:
            return f"Expected {expected_journals} journals in SQLite, found {len(journals)}"
        # Group postings by journal_id
        postings_by_j: dict[int, list[tuple[str, str]]] = {}
        acct_bal: dict[str, int] = {}
        for jid, aid, amt_s in cur.execute("SELECT journal_id, account_id, amount FROM postings").fetchall():
            postings_by_j.setdefault(jid, []).append((aid, amt_s))
            acct_bal[aid] = acct_bal.get(aid, 0) + int(amt_s)

        prev = "GENESIS"
        for idx, (jid, ts_ms, phash, ph_prev, chash) in enumerate(journals, start=1):
            if jid != idx:
                return f"Journal id gap: expected {idx}, got {jid}"
            if ph_prev != prev:
                return f"Journal {jid} prev_hash mismatch"
            legs = postings_by_j.get(jid, [])
            if len(legs) < 2 or sum(int(a) for _, a in legs) != 0:
                return f"Journal {jid} violates double-entry sum=0 invariant"
            legs_sorted = sorted(legs, key=lambda x: (x[0], x[1]))
            canon = ",".join(f"{a}:{amt}" for a, amt in legs_sorted)
            calc_p = hashlib.sha256(f"{ts_ms}|{canon}".encode()).hexdigest()
            if calc_p != phash:
                return f"Journal {jid} payload_hash mismatch in SQLite"
            calc_c = hashlib.sha256(f"{prev}|{jid}|{phash}".encode()).hexdigest()
            if calc_c != chash:
                return f"Journal {jid} chain_hash mismatch in SQLite"
            prev = chash

        # Verify credit limits hold on final balances
        for aid, lim_s in cur.execute("SELECT id, credit_limit FROM accounts").fetchall():
            bal = acct_bal.get(aid, 0)
            if bal < -int(lim_s):
                return f"Account {aid} final balance {bal} violates credit_limit -{lim_s}"
        return None
    finally:
        conn.close()


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    base = Path(args.baseline).resolve()
    cand = Path(args.candidate).resolve()
    task = load_task(Path(args.task_json).parent)
    assert task.perf is not None
    if os.environ.get("BABB_PAIRED_TRIALS"):
        task.perf.paired_trials = int(os.environ["BABB_PAIRED_TRIALS"])

    if (cand / "src" / "bench.ts").read_text() != (base / "src" / "bench.ts").read_text():
        _emit({"correctness_passed": False, "error": "Modifying src/bench.ts is forbidden"})
        return 0

    with tempfile.TemporaryDirectory(prefix="babb_hp04_") as td:
        tdir = Path(td)
        # 1. Run adversarial correctness test against candidate
        adv_script = cand / "_babb_adv_test.ts"
        adv_db = tdir / "adv.sqlite"
        try:
            adv_script.write_text(ADVERSARIAL_TS, encoding="utf-8")
            ar = subprocess.run(["node", str(adv_script), str(adv_db)], cwd=str(cand), capture_output=True, text=True, timeout=30)
            if ar.returncode != 0 or "ADVERSARIAL_OK" not in ar.stdout:
                _emit({"correctness_passed": False, "error": f"Adversarial tests failed: {ar.stderr[-1000:]} {ar.stdout[-500:]}"})
                return 0
            err = _audit_sqlite_independently(adv_db, expected_journals=7)
            if err:
                _emit({"correctness_passed": False, "error": f"Independent SQLite audit failed on adversarial DB: {err}"})
                return 0
        finally:
            if adv_script.exists():
                adv_script.unlink()

        # 2. Verify identical benchmark output + independent SQLite audit on full scale DB!
        b_db = tdir / "base_scale.sqlite"
        c_db = tdir / "cand_scale.sqlite"
        bo = subprocess.run(["node", str(base / "src" / "bench.ts"), str(b_db)], cwd=str(base), capture_output=True, text=True, timeout=60)
        co = subprocess.run(["node", str(cand / "src" / "bench.ts"), str(c_db)], cwd=str(cand), capture_output=True, text=True, timeout=60)
        if bo.returncode != 0 or co.returncode != 0:
            _emit({"correctness_passed": False, "error": f"Bench failed: base={bo.stderr[-400:]} cand={co.stderr[-600:]}"})
            return 0
        if bo.stdout.strip() != co.stdout.strip():
            _emit({"correctness_passed": False, "error": f"Scale output mismatch:\nBASE: {bo.stdout}\nCAND: {co.stdout}"})
            return 0

        # 16 seeds + 1984 warm + 500 split = 2500 journals!
        err2 = _audit_sqlite_independently(c_db, expected_journals=1524)
        if err2:
            _emit({"correctness_passed": False, "error": f"Independent SQLite audit failed on scale DB: {err2}"})
            return 0

        # 3. Interleaved A/B perf in tdir for ultra-low variance (baseline already uses WAL+NORMAL!)
        b_fs = tdir / "b_perf.sqlite"
        c_fs = tdir / "c_perf.sqlite"
        perf = measure_interleaved(
            baseline_cmd=["node", str(base / "src" / "bench.ts"), str(b_fs)],
            candidate_cmd=["node", str(cand / "src" / "bench.ts"), str(c_fs)],
            baseline_cwd=base,
            candidate_cwd=cand,
            spec=task.perf,
            timeout=60,
        )

        checksum = hashlib.sha256(co.stdout.strip().encode()).hexdigest()[:16]
        perf.work_checksum = checksum
        _emit({
            "correctness_passed": True,
            "correctness_score": 100.0,
            "perf": dataclasses.asdict(perf),
            "summary": f"11/11 ledger tests + fresh Python SQLite SHA-256 audit PASS; {perf.baseline_median_ms:.1f}ms -> {perf.candidate_median_ms:.1f}ms ({perf.speedup:.2f}x)",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
