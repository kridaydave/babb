# Breaking SDK v1 → v2 Monorepo Migration

`packages/sdk` was upgraded to v2 with breaking API changes:
- `client.createCharge(...)` (which threw on errors) was replaced by `client.charges.create({ amountCents, currency, customerId, idempotencyKey })` returning a discriminated `Result<Charge, SdkError>` (`{ ok: true, value } | { ok: false, error }`).
- `client.listInvoices(customerId)` was replaced by an async generator `client.invoices.iterate({ customerId, pageSize })`.
- `verifyWebhook(body, sig, secret)` was replaced by `webhooks.constructEvent({ payload, signature, secret, toleranceSec })` returning `Result<WebhookEvent, WebhookError>`.

`packages/billing-svc/src/billing.ts` and `packages/webhook-worker/src/worker.ts` still target v1 and currently fail `node test_all.ts`.

Migrate both packages to `packages/sdk` v2 cleanly without modifying `packages/sdk/src/index.ts`. Preserve idempotency key forwarding, structured retryable vs terminal error handling, full pagination across pages, and timestamp tolerance enforcement. Do not use `any`, `as any`, `@ts-ignore`, or `@ts-expect-error`.
