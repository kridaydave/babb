from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

HIDDEN_TEST_GO = r'''package billing

import (
	"sync"
	"testing"
)

func TestHiddenValidation(t *testing.T) {
	if _, err := CalculateInvoice(InvoiceRequest{Region: ""}); err == nil {
		t.Fatal("expected error for empty region")
	}
	if _, err := CalculateInvoice(InvoiceRequest{
		Region: "US-CA",
		Items:  []LineItem{{SKU: "x", Quantity: -1, UnitPriceCents: 100}},
	}); err == nil {
		t.Fatal("expected error for negative quantity")
	}
	if _, err := CalculateInvoice(InvoiceRequest{
		Region: "US-CA",
		Items:  []LineItem{{SKU: "x", Quantity: 1, UnitPriceCents: -5}},
	}); err == nil {
		t.Fatal("expected error for negative price")
	}
	if _, err := CalculateInvoice(InvoiceRequest{
		Region: "US-CA",
		Items:  []LineItem{{SKU: "x", Quantity: 1, UnitPriceCents: 100, ActiveDays: 35, TotalDays: 30}},
	}); err == nil {
		t.Fatal("expected error for activeDays > totalDays")
	}
}

func TestHiddenInvariants(t *testing.T) {
	// Proration half-up + promo cap at 50% + EU-DE tax
	res, err := CalculateInvoice(InvoiceRequest{
		Region: "EU-DE",
		Items: []LineItem{
			{SKU: "seat", Quantity: 3, UnitPriceCents: 1000, ActiveDays: 10, TotalDays: 30}, // 1000
		},
		PromoCodes: []string{"SAVE20", "SAVE20", "FLAT500"}, // 400 + 500 = 900 -> capped at 500
	})
	if err != nil {
		t.Fatalf("unexpected err: %v", err)
	}
	if res.SubtotalCents != 1000 || res.DiscountCents != 500 || res.TaxCents != 95 || res.TotalCents != 595 {
		t.Fatalf("wrong billing math: %+v", res)
	}

	ex, err := CalculateInvoice(InvoiceRequest{
		Region:    "US-NY",
		TaxExempt: true,
		Items:     []LineItem{{SKU: "a", Quantity: 1, UnitPriceCents: 1000}},
	})
	if err != nil || ex.TaxCents != 0 || ex.TotalCents != 1000 {
		t.Fatalf("tax exempt broken: %+v %v", ex, err)
	}
}

func TestHiddenConcurrencyRaceFree(t *testing.T) {
	var wg sync.WaitGroup
	for g := 0; g < 16; g++ {
		wg.Add(1)
		go func(id int) {
			defer wg.Done()
			for i := 0; i < 100; i++ {
				res, err := CalculateInvoice(InvoiceRequest{
					Region:     "US-CA",
					Items:      []LineItem{{SKU: "s", Quantity: 2, UnitPriceCents: 1000}},
					PromoCodes: []string{"SAVE10", "FLAT500"},
				})
				if err != nil || res.TotalCents != 1407 {
					t.Errorf("concurrent mismatch: %+v %v", res, err)
				}
			}
		}(g)
	}
	wg.Wait()
}
'''


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def _structural_audit(pkg_dir: Path) -> tuple[list[str], float]:
    findings: list[str] = []
    penalty = 0.0
    for go_file in sorted(pkg_dir.glob("*.go")):
        if go_file.name.endswith("_test.go"):
            continue
        lines = go_file.read_text(encoding="utf-8").splitlines()
        # Check for package-level mutable vars
        for idx, line in enumerate(lines, 1):
            if re.match(r"^var\s+\w+", line):
                findings.append(f"{go_file.name}:{idx}: package-level mutable var ({line.strip()})")
                penalty += 15.0
        # Check max function length (soft cap 55 lines)
        fn_start = None
        fn_name = ""
        brace_depth = 0
        for idx, line in enumerate(lines, 1):
            m = re.match(r"^func\s+(?:\([^)]*\)\s*)?(\w+)", line)
            if m and brace_depth == 0:
                fn_start = idx
                fn_name = m.group(1)
            brace_depth += line.count("{") - line.count("}")
            if fn_start is not None and brace_depth == 0 and "}" in line:
                length = idx - fn_start + 1
                if length > 55:
                    findings.append(f"{go_file.name}:{fn_start}: function {fn_name} is {length} lines (>55)")
                    penalty += 10.0
                fn_start = None
    return findings, min(35.0, penalty)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    cand = Path(args.candidate)
    findings, pen = _structural_audit(cand)

    with tempfile.TemporaryDirectory(prefix="babb_refac_") as td:
        work = Path(td) / "pkg"
        shutil.copytree(cand, work)
        (work / "babb_hidden_test.go").write_text(HIDDEN_TEST_GO, encoding="utf-8")

        vet = subprocess.run(["go", "vet", "./..."], cwd=str(work), capture_output=True, text=True)
        if vet.returncode != 0:
            findings.append(f"go vet failed: {vet.stderr[:200]}")
            pen += 10.0

        test = subprocess.run(["go", "test", "-race", "-v", "./..."], cwd=str(work), capture_output=True, text=True, timeout=60)
        passed = test.returncode == 0
        _emit({
            "correctness_passed": passed,
            "correctness_score": 100.0 if passed else 0.0,
            "hygiene_findings": findings,
            "hygiene_penalty": pen,
            "summary": "Race-free refactor & invariants PASS" if passed else f"go test -race failed: {(test.stdout + test.stderr)[-600:]}",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
