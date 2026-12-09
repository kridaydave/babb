import { webhooks } from "../../sdk/src/index.ts";

export interface WebhookOutcome {
  accepted: boolean;
  eventId?: string;
  eventType?: string;
  reason?: string;
}

export function processWebhook(
  rawBody: string,
  signature: string,
  secret: string,
  nowSec?: number,
): WebhookOutcome {
  const res = webhooks.constructEvent({
    payload: rawBody,
    signature,
    secret,
    toleranceSec: 300,
    nowSec,
  });
  if (!res.ok) {
    return { accepted: false, reason: res.error.code };
  }
  return {
    accepted: true,
    eventId: res.value.id,
    eventType: res.value.type,
  };
}
