from __future__ import annotations

import argparse
import dataclasses
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from babb.eval.perf import measure_interleaved
from babb.registry import load_task

HARNESS_GO = r'''package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"sync"
	"sync/atomic"
	"time"

	"babb/kvstore"
)

func main() {
	s := kvstore.New()
	const nKeys = 4000
	keys := make([]string, nKeys)
	for i := 0; i < nKeys; i++ {
		k := fmt.Sprintf("tenant:%02d:item:%04d", i%16, i)
		keys[i] = k
		s.Set(k, fmt.Sprintf("val-%d", i), 0)
	}
	s.Set("ephem:1", "gone", 25*time.Millisecond)
	time.Sleep(40 * time.Millisecond)
	if _, ok := s.Get("ephem:1"); ok {
		fmt.Fprintln(os.Stderr, "expired key still visible")
		os.Exit(1)
	}
	if got := s.PrefixCount("tenant:03:"); got != 250 {
		fmt.Fprintf(os.Stderr, "expected prefix count 250, got %d\n", got)
		os.Exit(1)
	}

	const workers = 16
	const opsPerWorker = 4000
	var hits atomic.Int64
	t0 := time.Now()
	var wg sync.WaitGroup
	for w := 0; w < workers; w++ {
		wg.Add(1)
		go func(id int) {
			defer wg.Done()
			var localHits int64
			for i := 0; i < opsPerWorker; i++ {
				idx := (id*131 + i*17) % nKeys
				switch i % 10 {
				case 0:
					s.Set(keys[idx], fmt.Sprintf("v-%d-%d", id, i), 0)
				case 1:
					s.Incr(keys[idx], 1)
				default:
					if _, ok := s.Get(keys[idx]); ok {
						localHits++
					}
				}
			}
			hits.Add(localHits)
		}(w)
	}
	wg.Wait()
	elapsedMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	var totalCounter int64
	for _, k := range keys {
		totalCounter += s.GetCounter(k)
	}
	expectedIncr := int64(workers * (opsPerWorker / 10))
	if totalCounter != expectedIncr {
		fmt.Fprintf(os.Stderr, "counter sum mismatch: got %d want %d\n", totalCounter, expectedIncr)
		os.Exit(1)
	}
	snap, err := s.SnapshotJSON()
	if err != nil || len(snap) < 1000 {
		fmt.Fprintf(os.Stderr, "snapshot failed: %v\n", err)
		os.Exit(1)
	}
	h := sha256.Sum256([]byte(fmt.Sprintf("%d:%d:%d", hits.Load(), totalCounter, s.PrefixCount("tenant:00:"))))
	out, _ := json.Marshal(map[string]any{
		"metric_ms": elapsedMs,
		"checksum":  hex.EncodeToString(h[:8]),
	})
	fmt.Println("BABB_JSON_START")
	fmt.Println(string(out))
	fmt.Println("BABB_JSON_END")
}
'''


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def _build_harness(pkg_dir: Path, out_bin: Path) -> None:
    cmd_dir = pkg_dir / "cmd" / "babb_bench"
    cmd_dir.mkdir(parents=True, exist_ok=True)
    (cmd_dir / "main.go").write_text(HARNESS_GO, encoding="utf-8")
    res = subprocess.run(
        ["go", "build", "-o", str(out_bin), "./cmd/babb_bench"],
        cwd=str(pkg_dir),
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr or res.stdout)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    base = Path(args.baseline)
    cand = Path(args.candidate)
    task = load_task(Path(args.task_json).parent)
    assert task.perf is not None
    if os.environ.get("BABB_PAIRED_TRIALS"):
        task.perf.paired_trials = int(os.environ["BABB_PAIRED_TRIALS"])

    race = subprocess.run(["go", "test", "-race", "./..."], cwd=str(cand), capture_output=True, text=True)
    if race.returncode != 0:
        _emit({"correctness_passed": False, "error": f"go test -race failed: {race.stdout[-800:]} {race.stderr[-800:]}"})
        return 0

    vet = subprocess.run(["go", "vet", "./..."], cwd=str(cand), capture_output=True, text=True)
    hyg_findings = []
    hyg_pen = 0.0
    if vet.returncode != 0:
        hyg_findings.append(f"go vet warnings: {vet.stderr[:200]}")
        hyg_pen = 10.0

    with tempfile.TemporaryDirectory(prefix="babb_kv_") as td:
        tdir = Path(td)
        b_copy = tdir / "base_pkg"
        c_copy = tdir / "cand_pkg"
        shutil.copytree(base, b_copy)
        shutil.copytree(cand, c_copy)
        b_bin = tdir / "bench_base"
        c_bin = tdir / "bench_cand"
        try:
            _build_harness(b_copy, b_bin)
            _build_harness(c_copy, c_bin)
        except Exception as exc:
            _emit({"correctness_passed": False, "error": f"Build failed: {exc}"})
            return 0

        race_bench = subprocess.run(
            ["go", "run", "-race", "./cmd/babb_bench"],
            cwd=str(c_copy),
            capture_output=True,
            text=True,
            timeout=90,
        )
        if race_bench.returncode != 0:
            _emit({"correctness_passed": False, "error": f"Race detected in concurrent bench: {race_bench.stderr[-1000:]}"})
            return 0

        perf = measure_interleaved([str(b_bin)], [str(c_bin)], tdir, tdir, task.perf, timeout=90)
        _emit({
            "correctness_passed": True,
            "correctness_score": 100.0,
            "perf": dataclasses.asdict(perf),
            "hygiene_findings": hyg_findings,
            "hygiene_penalty": hyg_pen,
            "summary": f"Race-free PASS; {perf.baseline_median_ms:.1f}ms -> {perf.candidate_median_ms:.1f}ms ({perf.speedup:.2f}x)",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
