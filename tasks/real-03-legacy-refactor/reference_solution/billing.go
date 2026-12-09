package billing

import (
	"errors"
	"fmt"
)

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
	if req.Region == "" {
		return InvoiceResult{}, errors.New("region is required")
	}
	sub, err := computeSubtotal(req.Items)
	if err != nil {
		return InvoiceResult{}, err
	}
	disc := computeDiscount(sub, req.PromoCodes)
	taxable := sub - disc
	tax := computeTax(taxable, req.Region, req.TaxExempt)
	total := taxable + tax
	return InvoiceResult{
		SubtotalCents: sub,
		DiscountCents: disc,
		TaxCents:      tax,
		TotalCents:    total,
		Summary:       fmt.Sprintf("sub=%d disc=%d tax=%d total=%d", sub, disc, tax, total),
	}, nil
}

func computeSubtotal(items []LineItem) (int64, error) {
	var total int64
	for _, it := range items {
		if it.Quantity < 0 {
			return 0, fmt.Errorf("item %q has negative quantity %d", it.SKU, it.Quantity)
		}
		if it.UnitPriceCents < 0 {
			return 0, fmt.Errorf("item %q has negative unit price %d", it.SKU, it.UnitPriceCents)
		}
		if it.TotalDays < 0 {
			return 0, fmt.Errorf("item %q has negative total days %d", it.SKU, it.TotalDays)
		}
		if it.TotalDays > 0 {
			if it.ActiveDays < 1 || it.ActiveDays > it.TotalDays {
				return 0, fmt.Errorf("item %q active days %d outside [1,%d]", it.SKU, it.ActiveDays, it.TotalDays)
			}
			num := it.UnitPriceCents * it.Quantity * it.ActiveDays
			total += (num + it.TotalDays/2) / it.TotalDays
		} else {
			total += it.UnitPriceCents * it.Quantity
		}
	}
	return total, nil
}

func computeDiscount(subtotal int64, promos []string) int64 {
	var pct, flat int64
	for _, code := range promos {
		switch code {
		case "SAVE10":
			pct += 10
		case "SAVE20":
			pct += 20
		case "FLAT500":
			flat += 500
		}
	}
	disc := (subtotal*pct+50)/100 + flat
	maxDisc := subtotal / 2
	if disc > maxDisc {
		return maxDisc
	}
	return disc
}

func regionalTaxBps(region string) int64 {
	switch region {
	case "US-CA":
		return 825
	case "US-NY":
		return 887
	case "EU-DE":
		return 1900
	default:
		return 0
	}
}

func computeTax(taxable int64, region string, exempt bool) int64 {
	if exempt {
		return 0
	}
	bps := regionalTaxBps(region)
	return (taxable*bps + 5000) / 10000
}
