from __future__ import annotations

import math
import random
from ops import fused_residual_rmsnorm_swiglu


def _ref_py(x, residual, weight, gate, up, eps=1e-6):
    out_rows, h_rows = [], []
    for rx, rr, rg, ru in zip(x, residual, gate, up):
        h = [a + b for a, b in zip(rx, rr)]
        inv = 1.0 / math.sqrt(sum(v * v for v in h) / len(h) + eps)
        out = [(hv * inv * wv) * ((gv / (1.0 + math.exp(-gv))) * uv) for hv, wv, gv, uv in zip(h, weight, rg, ru)]
        out_rows.append(out)
        h_rows.append(h)
    return out_rows, h_rows


def main() -> None:
    rng = random.Random(123)
    rows, dim = 16, 192
    x = [[rng.uniform(-1.5, 1.5) for _ in range(dim)] for _ in range(rows)]
    r = [[rng.uniform(-1.5, 1.5) for _ in range(dim)] for _ in range(rows)]
    w = [rng.uniform(0.5, 1.5) for _ in range(dim)]
    g = [[rng.uniform(-2.0, 2.0) for _ in range(dim)] for _ in range(rows)]
    u = [[rng.uniform(-1.5, 1.5) for _ in range(dim)] for _ in range(rows)]
    out, h = fused_residual_rmsnorm_swiglu(x, r, w, g, u)
    ref_out, ref_h = _ref_py(x, r, w, g, u)
    max_err = max(abs(a - b) for ro, rro in zip(out, ref_out) for a, b in zip(ro, rro))
    max_h = max(abs(a - b) for rh, rrh in zip(h, ref_h) for a, b in zip(rh, rrh))
    assert max_err < 1e-5 and max_h < 1e-6, f"Mismatch: out={max_err}, h={max_h}"
    print(f"CPU numerical verification PASS (max_err={max_err:.2e})")


if __name__ == "__main__":
    main()
