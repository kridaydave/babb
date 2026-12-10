import { unlinkSync, existsSync } from "node:fs";
import { Ledger, type TransferInput } from "./ledger.ts";

const dbPath = process.argv[2];
if (!dbPath) {
  console.error("usage: node src/bench.ts <db_path>");
  process.exit(2);
}
for (const suffix of ["", "-wal", "-shm"]) {
  if (existsSync(dbPath + suffix)) unlinkSync(dbPath + suffix);
}

// Multi-connection benchmark: writerConn writes batches & transfers while readerConn runs live analytical queries!
const writerConn = new Ledger(dbPath);
const readerConn = new Ledger(dbPath);

const NUM_ACCTS = 24;
writerConn.createAccount("treasury", 10_000_000_000_000n);
for (let i = 0; i < NUM_ACCTS; i++) {
  writerConn.createAccount(`u_${i}`, 50_000n);
}

let ts = 1_700_000_000_000;
const seedBatch: TransferInput[] = [];
for (let i = 0; i < NUM_ACCTS; i++) {
  ts += 10;
  seedBatch.push({
    idempotencyKey: `seed_${i}`,
    tsMs: ts,
    legs: [
      { accountId: "treasury", amount: -50_000_000n },
      { accountId: `u_${i}`, amount: 50_000_000n },
    ],
  });
}
writerConn.postTransferBatch(seedBatch);

let rng = 0x123456789abcdef1n;
const nextInt = (mod: number): number => {
  rng ^= rng << 13n;
  rng &= (1n << 64n) - 1n;
  rng ^= rng >> 7n;
  rng ^= rng << 17n;
  rng &= (1n << 64n) - 1n;
  return Number(rng % BigInt(mod));
};

let checksum = 0n;
const baseTs = ts;
// Warm with 24 batches x 75 transfers = 1,800 journals
for (let b = 0; b < 18; b++) {
  const batch: TransferInput[] = [];
  for (let i = 0; i < 75; i++) {
    ts += 1000;
    const a = nextInt(NUM_ACCTS);
    let c = nextInt(NUM_ACCTS);
    if (c === a) c = (c + 1) % NUM_ACCTS;
    const amt = BigInt(100 + nextInt(5000));
    const fee = amt / 25n;
    batch.push({
      idempotencyKey: `warm_${b}_${i}`,
      tsMs: ts,
      legs: [
        { accountId: `u_${a}`, amount: -amt },
        { accountId: `u_${c}`, amount: amt - fee },
        { accountId: "treasury", amount: fee },
      ],
    });
  }
  const rcpts = writerConn.postTransferBatch(batch);
  for (const r of rcpts) checksum += BigInt(r.journalId);
}

// 4,500 interleaved queries on readerConn + live batch/single writes on writerConn!
for (let step = 0; step < 4500; step++) {
  ts += 500;
  if (step % 150 === 0) {
    const batch: TransferInput[] = [];
    for (let j = 0; j < 5; j++) {
      ts += 50;
      const a = nextInt(NUM_ACCTS);
      const c = (a + 3) % NUM_ACCTS;
      const amt = BigInt(200 + nextInt(3000));
      const fee = amt / 20n;
      batch.push({
        idempotencyKey: `live_${step}_${j}`,
        tsMs: ts,
        legs: [
          { accountId: `u_${a}`, amount: -amt },
          { accountId: `u_${c}`, amount: amt - fee },
          { accountId: "treasury", amount: fee },
        ],
      });
    }
    const rcpts = writerConn.postTransferBatch(batch);
    for (const r of rcpts) checksum += BigInt(r.journalId);
  } else if (step % 3 === 0) {
    const a = nextInt(NUM_ACCTS);
    const asOf = baseTs + nextInt(Math.max(1, ts - baseTs));
    checksum += readerConn.getBalanceAt(`u_${a}`, asOf);
  } else if (step % 3 === 1) {
    const a = nextInt(NUM_ACCTS);
    checksum += readerConn.getDebitVelocity(`u_${a}`, ts, 600_000);
  } else {
    const a = nextInt(NUM_ACCTS);
    const win = 500_000;
    const top = readerConn.getTopCounterparties(`u_${a}`, ts - win, ts, 3);
    for (const item of top) checksum += item.volume;
  }
}

const head = readerConn.verifyChain();
readerConn.close();
writerConn.close();
console.log(`OK count=${head.count} valid=${head.valid} head=${head.headHash.slice(0, 16)} chk=${checksum.toString()}`);
