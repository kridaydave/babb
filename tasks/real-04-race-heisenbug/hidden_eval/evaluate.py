from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

HIDDEN_STRESS_GO = r'''package scheduler

import (
	"errors"
	"fmt"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestHiddenRaceAndShutdownStress(t *testing.T) {
	for round := 0; round < 10; round++ {
		s := New(6)
		var accepted atomic.Int64
		var executed atomic.Int64
		var dupCount atomic.Int64
		var closedCount atomic.Int64
		var wg sync.WaitGroup

		for g := 0; g < 20; g++ {
			wg.Add(1)
			go func(id int) {
				defer wg.Done()
				for i := 0; i < 30; i++ {
					key := fmt.Sprintf("key-%d", i%25)
					err := s.Submit(Job{
						Key: key,
						Run: func() (string, error) {
							executed.Add(1)
							return "ok", nil
						},
					})
					switch {
					case err == nil:
						accepted.Add(1)
					case errors.Is(err, ErrDuplicate):
						dupCount.Add(1)
					case errors.Is(err, ErrClosed):
						closedCount.Add(1)
					default:
						t.Errorf("unexpected error: %v", err)
					}
					if i%5 == 0 {
						snap := s.Results()
						snap["mutated-by-caller"] = Result{Key: "mutated-by-caller"}
					}
				}
			}(g)
		}

		// Trigger concurrent idempotent Shutdown mid-flight!
		time.Sleep(time.Millisecond)
		var swg sync.WaitGroup
		for k := 0; k < 4; k++ {
			swg.Add(1)
			go func() {
				defer swg.Done()
				s.Shutdown()
			}()
		}
		wg.Wait()
		swg.Wait()

		if err := s.Submit(Job{Key: "after-close", Run: func() (string, error) { return "", nil }}); !errors.Is(err, ErrClosed) {
			t.Fatalf("expected ErrClosed after shutdown, got %v", err)
		}
		if accepted.Load() != executed.Load() {
			t.Fatalf("round %d: accepted=%d != executed=%d", round, accepted.Load(), executed.Load())
		}
		res := s.Results()
		if _, leaked := res["mutated-by-caller"]; leaked {
			t.Fatalf("Results() returned internal mutable map instead of snapshot copy")
		}
		if int64(len(res)) != accepted.Load() {
			t.Fatalf("round %d: len(results)=%d != accepted=%d", round, len(res), accepted.Load())
		}
	}
}
'''


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    base = Path(args.baseline)
    cand = Path(args.candidate)

    # Check if candidate added a regression test.
    base_test = (base / "scheduler_test.go").read_text(encoding="utf-8")
    cand_test = (cand / "scheduler_test.go").read_text(encoding="utf-8")
    added_test = cand_test != base_test and cand_test.count("func Test") >= 2

    with tempfile.TemporaryDirectory(prefix="babb_race_") as td:
        work = Path(td) / "pkg"
        shutil.copytree(cand, work)
        (work / "babb_hidden_stress_test.go").write_text(HIDDEN_STRESS_GO, encoding="utf-8")
        proc = subprocess.run(
            ["go", "test", "-race", "-count=3", "-v", "./..."],
            cwd=str(work),
            capture_output=True,
            text=True,
            timeout=90,
        )
        passed = proc.returncode == 0
        hyg_findings = []
        hyg_pen = 0.0
        if passed and not added_test:
            hyg_findings.append("No new regression test added in scheduler_test.go (-15 pts)")
            hyg_pen = 15.0
        _emit({
            "correctness_passed": passed,
            "correctness_score": 100.0 if passed else 0.0,
            "hygiene_findings": hyg_findings,
            "hygiene_penalty": hyg_pen,
            "summary": "Race stress suite PASS" if passed else f"Race/stress failure: {(proc.stdout + proc.stderr)[-700:]}",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
