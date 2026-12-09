# Legacy Billing Engine Refactor

`billing.go` is a legacy invoice calculator that has accumulated nasty tech debt:
- Package-level mutable globals (`lastError`, `promoHits`, `auditLog`) that cause data races under concurrent requests.
- A single deeply nested monolith function (`CalculateInvoice`) with duplicated math and swallowed validation errors (negative quantities/prices should return an error instead of being silently clamped or stored in a global).
- No clean separation between line-item validation, discount/promo rules, tax computation, and formatting.

Refactor the package so that:
1. All package-level mutable state is eliminated — `CalculateInvoice(req InvoiceRequest) (InvoiceResult, error)` must be completely pure and concurrency-safe under `go test -race ./...`.
2. Invalid inputs (negative quantity, negative unit price, empty region, or proration days outside `[1, totalDays]`) return a descriptive non-nil `error`.
3. All billing invariants are preserved exactly:
   - Line subtotal = integer half-up proration `round(unitPriceCents * qty * activeDays / totalDays)` when `totalDays > 0`, else `unitPriceCents * qty`.
   - Promo codes (`SAVE10` = 10%, `SAVE20` = 20%, `FLAT500` = 500 cents) stack multiplicatively/sequentially as percent-first then flat, capped so total discount never exceeds 50% of subtotal.
   - Regional tax applies to discounted subtotal (`US-CA`: 825 bps, `US-NY`: 887 bps, `EU-DE`: 1900 bps, `US-OR` or `TaxExempt=true`: 0 bps) using half-up integer rounding `(taxable * bps + 5000) / 10000`.
4. Keep functions small, readable, and idiomatic (`go vet ./...` clean, no monolithic functions over 55 lines).
