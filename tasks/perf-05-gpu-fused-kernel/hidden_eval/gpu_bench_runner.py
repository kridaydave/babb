from __future__ import annotations

import importlib.util
import json
import statistics
import sys
from pathlib import Path

import torch


def _load_ops(path: Path, mod_name: str):
    sys.path.insert(0, str(path))
    try:
        spec = importlib.util.spec_from_file_location(mod_name, path / "ops.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.pop(0)


def _time_cuda(fn, iters: int = 30) -> float:
    torch.cuda.synchronize()
    start = torch.cuda.Event(enable_timing=True)
    end = torch.cuda.Event(enable_timing=True)
    start.record()
    for _ in range(iters):
        fn()
    end.record()
    torch.cuda.synchronize()
    return float(start.elapsed_time(end)) / iters


def main() -> int:
    root = Path(sys.argv[1])
    base_mod = _load_ops(root / "baseline", "base_ops")
    cand_mod = _load_ops(root / "candidate", "cand_ops")

    device = "cuda"
    for shape, dtype, tol in [
        ((8, 128, 1536), torch.float16, 2e-2),
        ((4, 256, 3072), torch.float16, 2e-2),
        ((2, 64, 1024), torch.float32, 1e-4),
    ]:
        torch.manual_seed(42)
        x = torch.randn(shape, device=device, dtype=dtype)
        r = torch.randn(shape, device=device, dtype=dtype)
        w = torch.randn((shape[-1],), device=device, dtype=dtype)
        g = torch.randn(shape, device=device, dtype=dtype)
        u = torch.randn(shape, device=device, dtype=dtype)
        bo, bh = base_mod.fused_residual_rmsnorm_swiglu(x, r, w, g, u)
        co, ch = cand_mod.fused_residual_rmsnorm_swiglu(x, r, w, g, u)
        if not torch.allclose(bo, co, rtol=tol, atol=tol) or not torch.allclose(bh, ch, rtol=tol, atol=tol):
            print("BABB_JSON_START")
            print(json.dumps({"correctness_passed": False, "error": f"Numerical mismatch for shape={shape} dtype={dtype}"}))
            print("BABB_JSON_END")
            return 0

    shape = (16, 512, 4096)
    torch.manual_seed(7)
    x = torch.randn(shape, device=device, dtype=torch.float16)
    r = torch.randn(shape, device=device, dtype=torch.float16)
    w = torch.randn((shape[-1],), device=device, dtype=torch.float16)
    g = torch.randn(shape, device=device, dtype=torch.float16)
    u = torch.randn(shape, device=device, dtype=torch.float16)

    for _ in range(5):
        base_mod.fused_residual_rmsnorm_swiglu(x, r, w, g, u)
        cand_mod.fused_residual_rmsnorm_swiglu(x, r, w, g, u)

    base_ms, cand_ms = [], []
    for trial in range(5):
        if trial % 2 == 0:
            base_ms.append(_time_cuda(lambda: base_mod.fused_residual_rmsnorm_swiglu(x, r, w, g, u)))
            cand_ms.append(_time_cuda(lambda: cand_mod.fused_residual_rmsnorm_swiglu(x, r, w, g, u)))
        else:
            cand_ms.append(_time_cuda(lambda: cand_mod.fused_residual_rmsnorm_swiglu(x, r, w, g, u)))
            base_ms.append(_time_cuda(lambda: base_mod.fused_residual_rmsnorm_swiglu(x, r, w, g, u)))

    b_med = statistics.median(base_ms)
    c_med = statistics.median(cand_ms)
    spd = b_med / c_med if c_med > 0 else 0.0
    print("BABB_JSON_START")
    print(json.dumps({
        "correctness_passed": True,
        "baseline_median_ms": round(b_med, 4),
        "candidate_median_ms": round(c_med, 4),
        "baseline_range_ms": [round(min(base_ms), 4), round(max(base_ms), 4)],
        "candidate_range_ms": [round(min(cand_ms), 4), round(max(cand_ms), 4)],
        "baseline_cv": round(statistics.stdev(base_ms) / statistics.mean(base_ms), 4),
        "candidate_cv": round(statistics.stdev(cand_ms) / statistics.mean(cand_ms), 4),
        "speedup": round(spd, 3),
        "effective_speedup": round(spd, 3),
        "paired_trials": 5,
        "noisy": False,
        "raw_baseline_ms": [round(v, 4) for v in base_ms],
        "raw_candidate_ms": [round(v, 4) for v in cand_ms],
        "gpu_name": torch.cuda.get_device_name(0),
    }))
    print("BABB_JSON_END")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
