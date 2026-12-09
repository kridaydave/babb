import crypto from "node:crypto";

export type Result<T, E> = { ok: true; value: T } | { ok: false; error: E };

export interface SdkError {
  code: "rate_limited" | "card_declined" | "invalid_request";
  retryable: boolean;
  message: string;
}

export interface Charge {
  id: string;
  amountCents: number;
  currency: "USD" | "EUR";
  customerId: string;
  idempotencyKey: string;
}

export interface Invoice {
  id: string;
  customerId: string;
  amountCents: number;
  paid: boolean;
}

export interface WebhookEvent {
  id: string;
  type: "charge.succeeded" | "charge.failed";
  chargeId: string;
  timestampSec: number;
}

export interface WebhookError {
  code: "bad_signature" | "expired_timestamp" | "malformed_json";
  message: string;
}

export class PaymentsClient {
  private readonly chargesByKey = new Map<string, Charge>();
  private readonly invoicesByCustomer = new Map<string, Invoice[]>();
  private failOnceKeys = new Set<string>();

  constructor(seed?: { invoices?: Invoice[]; transientFailKeys?: string[] }) {
    for (const inv of seed?.invoices ?? []) {
      const list = this.invoicesByCustomer.get(inv.customerId) ?? [];
      list.push(inv);
      this.invoicesByCustomer.set(inv.customerId, list);
    }
    for (const k of seed?.transientFailKeys ?? []) this.failOnceKeys.add(k);
  }

  readonly charges = {
    create: async (params: {
      amountCents: number;
      currency: "USD" | "EUR";
      customerId: string;
      idempotencyKey: string;
    }): Promise<Result<Charge, SdkError>> => {
      if (params.amountCents <= 0) {
        return { ok: false, error: { code: "invalid_request", retryable: false, message: "amount must be positive" } };
      }
      if (this.failOnceKeys.has(params.idempotencyKey)) {
        this.failOnceKeys.delete(params.idempotencyKey);
        return { ok: false, error: { code: "rate_limited", retryable: true, message: "try again" } };
      }
      if (params.customerId === "cus_declined") {
        return { ok: false, error: { code: "card_declined", retryable: false, message: "card declined" } };
      }
      const existing = this.chargesByKey.get(params.idempotencyKey);
      if (existing) return { ok: true, value: existing };
      const ch: Charge = {
        id: `ch_${this.chargesByKey.size + 1}`,
        amountCents: params.amountCents,
        currency: params.currency,
        customerId: params.customerId,
        idempotencyKey: params.idempotencyKey,
      };
      this.chargesByKey.set(params.idempotencyKey, ch);
      return { ok: true, value: ch };
    },
  };

  readonly invoices = {
    iterate: async function* (
      this: PaymentsClient,
      params: { customerId: string; pageSize?: number },
    ): AsyncGenerator<Invoice[], void, void> {
      const all = this.invoicesByCustomer.get(params.customerId) ?? [];
      const size = Math.max(1, params.pageSize ?? 2);
      for (let i = 0; i < all.length; i += size) {
        yield all.slice(i, i + size);
      }
    }.bind(this),
  };
}

export const webhooks = {
  sign(payload: string, secret: string): string {
    return crypto.createHmac("sha256", secret).update(payload).digest("hex");
  },
  constructEvent(params: {
    payload: string;
    signature: string;
    secret: string;
    toleranceSec: number;
    nowSec?: number;
  }): Result<WebhookEvent, WebhookError> {
    const expected = webhooks.sign(params.payload, params.secret);
    if (params.signature !== expected) {
      return { ok: false, error: { code: "bad_signature", message: "invalid hmac" } };
    }
    let parsed: unknown;
    try {
      parsed = JSON.parse(params.payload);
    } catch {
      return { ok: false, error: { code: "malformed_json", message: "bad json" } };
    }
    const ev = parsed as WebhookEvent;
    const now = params.nowSec ?? Math.floor(Date.now() / 1000);
    if (Math.abs(now - ev.timestampSec) > params.toleranceSec) {
      return { ok: false, error: { code: "expired_timestamp", message: "timestamp outside tolerance" } };
    }
    return { ok: true, value: ev };
  },
};
