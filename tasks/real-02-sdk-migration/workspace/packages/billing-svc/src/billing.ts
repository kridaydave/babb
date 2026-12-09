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
  // Broken v1 call site:
  const c = client as unknown as { createCharge: (a: number, b: string, c: string) => Promise<{ id: string }> };
  const ch = await c.createCharge(req.amountCents, req.currency, req.customerId);
  return { status: "charged", chargeId: ch.id, attempts: 1 };
}

export async function totalUnpaidCents(client: PaymentsClient, customerId: string): Promise<number> {
  // Broken v1 call site:
  const c = client as unknown as { listInvoices: (id: string) => Promise<Array<{ amountCents: number; paid: boolean }>> };
  const invs = await c.listInvoices(customerId);
  return invs.filter((i) => !i.paid).reduce((acc, i) => acc + i.amountCents, 0);
}
