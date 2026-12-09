from __future__ import annotations

import math


def fused_residual_rmsnorm_swiglu_impl(x, residual, weight, gate, up, eps: float = 1e-6):
    try:
        import torch
        import torch.nn.functional as F

        if isinstance(x, torch.Tensor):
            h = x + residual
            h_f32 = h.float()
            rms = torch.rsqrt(h_f32.pow(2).mean(dim=-1, keepdim=True) + eps)
            norm = (h_f32 * rms).to(x.dtype) * weight
            gated = F.silu(gate.float()).to(x.dtype) * up
            out = norm * gated
            return out, h
    except ImportError:
        pass

    out_rows = []
    h_rows = []
    for row_x, row_r, row_g, row_u in zip(x, residual, gate, up):
        h = [a + b for a, b in zip(row_x, row_r)]
        mean_sq = sum(v * v for v in h) / len(h)
        inv_rms = 1.0 / math.sqrt(mean_sq + eps)
        out = [
            (hv * inv_rms * wv) * ((gv / (1.0 + math.exp(-gv))) * uv)
            for hv, wv, gv, uv in zip(h, weight, row_g, row_u)
        ]
        out_rows.append(out)
        h_rows.append(h)
    return out_rows, h_rows
