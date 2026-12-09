import type { PaymentsClient } from "../../sdk/src/index.ts";

export interface BillRequest {
  customerId: string;
  amountCents: number;
  currency: "USD" | "EUR";
  orderId: string;
}

export interface BillOutcome {
  status: "charged" | "declined" | "error";
  chargeId?: string;
  errorCode?: string;
  attempts: number;
}

export async function billCustomer(client: PaymentsClient, req: BillRequest): Promise<BillOutcome> {
  const maxAttempts = 3;
  let attempts = 0;
  while (attempts < maxAttempts) {
    attempts += 1;
    const res = await client.charges.create({
      amountCents: req.amountCents,
      currency: req.currency,
      customerId: req.customerId,
      idempotencyKey: req.orderId,
    });
    if (res.ok) {
      return { status: "charged", chargeId: res.value.id, attempts };
    }
    if (res.error.retryable && attempts < maxAttempts) {
      continue;
    }
    if (res.error.code === "card_declined") {
      return { status: "declined", errorCode: res.error.code, attempts };
    }
    return { status: "error", errorCode: res.error.code, attempts };
  }
  return { status: "error", errorCode: "rate_limited", attempts };
}

export async function totalUnpaidCents(client: PaymentsClient, customerId: string): Promise<number> {
  let total = 0;
  for await (const page of client.invoices.iterate({ customerId, pageSize: 2 })) {
    for (const inv of page) {
      if (!inv.paid) total += inv.amountCents;
    }
  }
  return total;
}
