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
  _nowSec?: number,
): WebhookOutcome {
  // Broken v1 call site:
  throw new Error(`Unmigrated v1 verifyWebhook(${rawBody.length}, ${signature.length}, ${secret.length})`);
}
