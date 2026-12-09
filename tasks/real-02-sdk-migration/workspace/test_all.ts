import assert from "node:assert/strict";
import { PaymentsClient, webhooks } from "./packages/sdk/src/index.ts";
import { billCustomer, totalUnpaidCents } from "./packages/billing-svc/src/billing.ts";
import { processWebhook } from "./packages/webhook-worker/src/worker.ts";

const client = new PaymentsClient({
  invoices: [
    { id: "inv_1", customerId: "cus_1", amountCents: 1200, paid: false },
    { id: "inv_2", customerId: "cus_1", amountCents: 3000, paid: true },
    { id: "inv_3", customerId: "cus_1", amountCents: 800, paid: false },
  ],
  transientFailKeys: ["order-1"],
});

const billed = await billCustomer(client, {
  customerId: "cus_1",
  amountCents: 2500,
  currency: "USD",
  orderId: "order-1",
});
assert.equal(billed.status, "charged");
assert(billed.chargeId?.startsWith("ch_"));

const unpaid = await totalUnpaidCents(client, "cus_1");
assert.equal(unpaid, 2000);

const nowSec = 1700000000;
const payload = JSON.stringify({ id: "ev_1", type: "charge.succeeded", chargeId: "ch_1", timestampSec: nowSec });
const sig = webhooks.sign(payload, "whsec_test");
const wh = processWebhook(payload, sig, "whsec_test", nowSec);
assert.equal(wh.accepted, true);
assert.equal(wh.eventId, "ev_1");
console.log("monorepo smoke tests passed");
