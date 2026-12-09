package billing

import "fmt"

// Legacy global mutable state (racy under concurrency!)
var lastError error
var promoHits = map[string]int{}
var auditLog []string

type LineItem struct {
	SKU            string
	Quantity       int64
	UnitPriceCents int64
	ActiveDays     int64
	TotalDays      int64
}

type InvoiceRequest struct {
	Region     string
	TaxExempt  bool
	Items      []LineItem
	PromoCodes []string
}

type InvoiceResult struct {
	SubtotalCents int64
	DiscountCents int64
	TaxCents      int64
	TotalCents    int64
	Summary       string
}

func CalculateInvoice(req InvoiceRequest) (InvoiceResult, error) {
	lastError = nil
	var sub int64
	for _, it := range req.Items {
		if it.Quantity < 0 || it.UnitPriceCents < 0 {
			lastError = fmt.Errorf("bad item")
			// Legacy bug: swallows error and skips!
			continue
		}
		if it.TotalDays > 0 {
			num := it.UnitPriceCents * it.Quantity * it.ActiveDays
			sub += (num + it.TotalDays/2) / it.TotalDays
		} else {
			sub += it.UnitPriceCents * it.Quantity
		}
	}
	var pct int64
	var flat int64
	for _, p := range req.PromoCodes {
		promoHits[p]++
		if p == "SAVE10" {
			pct += 10
		} else if p == "SAVE20" {
			pct += 20
		} else if p == "FLAT500" {
			flat += 500
		}
	}
	disc := (sub*pct+50)/100 + flat
	if disc > sub/2 {
		disc = sub / 2
	}
	taxable := sub - disc
	var bps int64
	if !req.TaxExempt {
		if req.Region == "US-CA" {
			bps = 825
		} else if req.Region == "US-NY" {
			bps = 887
		} else if req.Region == "EU-DE" {
			bps = 1900
		}
	}
	tax := (taxable*bps + 5000) / 10000
	tot := taxable + tax
	auditLog = append(auditLog, fmt.Sprintf("%s:%d", req.Region, tot))
	return InvoiceResult{
		SubtotalCents: sub,
		DiscountCents: disc,
		TaxCents:      tax,
		TotalCents:    tot,
		Summary:       fmt.Sprintf("sub=%d disc=%d tax=%d total=%d", sub, disc, tax, tot),
	}, nil
}
