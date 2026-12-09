package billing

import "testing"

func TestSmokeInvoice(t *testing.T) {
	res, err := CalculateInvoice(InvoiceRequest{
		Region: "US-CA",
		Items: []LineItem{
			{SKU: "pro", Quantity: 2, UnitPriceCents: 1000},
		},
		PromoCodes: []string{"SAVE10"},
	})
	if err != nil {
		t.Fatalf("unexpected err: %v", err)
	}
	if res.SubtotalCents != 2000 || res.DiscountCents != 200 || res.TaxCents != 149 || res.TotalCents != 1949 {
		t.Fatalf("unexpected result: %+v", res)
	}
}
