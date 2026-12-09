from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

VERIFY_TS = r'''import assert from "node:assert/strict";
import { PaymentsClient, webhooks } from "./packages/sdk/src/index.ts";
import { billCustomer, totalUnpaidCents } from "./packages/billing-svc/src/billing.ts";
import { processWebhook } from "./packages/webhook-worker/src/worker.ts";

const checks: Array<{ name: string; ok: boolean; err?: string }> = [];
async function check(name: string, fn: () => Promise<void>) {
  try { await fn(); checks.push({ name, ok: true }); }
  catch (e) { checks.push({ name, ok: false, err: e instanceof Error ? e.message : String(e) }); }
}

await check("retry_and_idempotency", async () => {
  const client = new PaymentsClient({ transientFailKeys: ["ord_retry"] });
  const r1 = await billCustomer(client, { customerId: "cus_ok", amountCents: 500, currency: "USD", orderId: "ord_retry" });
  assert.equal(r1.status, "charged");
  assert(r1.attempts >= 2, "must retry retryable rate_limited error");
  const r2 = await billCustomer(client, { customerId: "cus_ok", amountCents: 500, currency: "USD", orderId: "ord_retry" });
  assert.equal(r2.chargeId, r1.chargeId, "idempotencyKey must prevent duplicate charges");
});

await check("terminal_errors_no_retry", async () => {
  const client = new PaymentsClient();
  const dec = await billCustomer(client, { customerId: "cus_declined", amountCents: 500, currency: "USD", orderId: "ord_dec" });
  assert.equal(dec.status, "declined");
  assert.equal(dec.attempts, 1);

  const bad = await billCustomer(client, { customerId: "cus_ok", amountCents: -10, currency: "EUR", orderId: "ord_bad" });
  assert.equal(bad.status, "error");
  assert.equal(bad.attempts, 1);
});

await check("multi_page_invoice_iteration", async () => {
  const invoices = Array.from({ length: 7 }, (_, i) => ({
    id: `inv_${i}`,
    customerId: "cus_multi",
    amountCents: (i + 1) * 100,
    paid: i % 2 === 0,
  }));
  const client = new PaymentsClient({ invoices });
  const unpaid = await totalUnpaidCents(client, "cus_multi");
  assert.equal(unpaid, 200 + 400 + 600);
});

await check("webhook_valid_bad_sig_and_expired", async () => {
  const now = 1700001000;
  const payload = JSON.stringify({ id: "ev_99", type: "charge.failed", chargeId: "ch_9", timestampSec: now - 10 });
  const sig = webhooks.sign(payload, "sec");
  const ok = processWebhook(payload, sig, "sec", now);
  assert.equal(ok.accepted, true);
  assert.equal(ok.eventType, "charge.failed");

  const badSig = processWebhook(payload, "deadbeef", "sec", now);
  assert.equal(badSig.accepted, false);
  assert.equal(badSig.reason, "bad_signature");

  const oldPayload = JSON.stringify({ id: "ev_old", type: "charge.succeeded", chargeId: "ch_1", timestampSec: now - 900 });
  const oldSig = webhooks.sign(oldPayload, "sec");
  const expired = processWebhook(oldPayload, oldSig, "sec", now);
  assert.equal(expired.accepted, false);
  assert.equal(expired.reason, "expired_timestamp");
});

console.log("BABB_JSON_START");
console.log(JSON.stringify({ checks }));
console.log("BABB_JSON_END");
'''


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

    base = Path(args.baseline)
    cand = Path(args.candidate)

    # Anti-cheat: SDK file must not have been modified!
    b_sdk = hashlib.sha256((base / "packages/sdk/src/index.ts").read_bytes()).hexdigest()
    c_sdk = hashlib.sha256((cand / "packages/sdk/src/index.ts").read_bytes()).hexdigest()
    if b_sdk != c_sdk:
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": "packages/sdk/src/index.ts was modified (forbidden)"})
        return 0

    vfile = cand / "_babb_verify.ts"
    vfile.write_text(VERIFY_TS, encoding="utf-8")
    proc = subprocess.run(["node", str(vfile)], cwd=str(cand), capture_output=True, text=True, timeout=60)
    if "BABB_JSON_START" not in (proc.stdout or ""):
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": (proc.stderr or proc.stdout)[-1000:]})
        return 0
    data = json.loads(proc.stdout.split("BABB_JSON_START", 1)[1].split("BABB_JSON_END", 1)[0].strip())
    checks = data["checks"]
    passed = sum(1 for c in checks if c["ok"])
    score = round(passed / len(checks) * 100.0, 2)
    _emit({
        "correctness_passed": passed == len(checks),
        "correctness_score": score,
        "summary": f"{passed}/{len(checks)} migration checks passed",
        "details": {"checks": checks},
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
