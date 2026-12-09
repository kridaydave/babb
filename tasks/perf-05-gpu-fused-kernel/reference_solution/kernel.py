from __future__ import annotations

import math

try:
    import torch
    import triton
    import triton.language as tl

    @triton.jit
    def _fused_res_rmsnorm_swiglu_kernel(
        X_ptr,
        R_ptr,
        W_ptr,
        G_ptr,
        U_ptr,
        OUT_ptr,
        H_ptr,
        stride_row,
        N_COLS: tl.constexpr,
        EPS: tl.constexpr,
        BLOCK_SIZE: tl.constexpr,
    ):
        row_idx = tl.program_id(0)
        row_off = row_idx * stride_row
        cols = tl.arange(0, BLOCK_SIZE)
        mask = cols < N_COLS

        x = tl.load(X_ptr + row_off + cols, mask=mask, other=0.0).to(tl.float32)
        r = tl.load(R_ptr + row_off + cols, mask=mask, other=0.0).to(tl.float32)
        h = x + r
        tl.store(H_ptr + row_off + cols, h, mask=mask)

        mean_sq = tl.sum(h * h, axis=0) / N_COLS
        inv_rms = tl.math.rsqrt(mean_sq + EPS)

        w = tl.load(W_ptr + cols, mask=mask, other=0.0).to(tl.float32)
        g = tl.load(G_ptr + row_off + cols, mask=mask, other=0.0).to(tl.float32)
        u = tl.load(U_ptr + row_off + cols, mask=mask, other=0.0).to(tl.float32)

        silu_g = g * tl.sigmoid(g)
        out = (h * inv_rms * w) * (silu_g * u)
        tl.store(OUT_ptr + row_off + cols, out, mask=mask)

    HAS_TRITON = True
except ImportError:
    HAS_TRITON = False


def fused_residual_rmsnorm_swiglu_impl(x, residual, weight, gate, up, eps: float = 1e-6):
    if HAS_TRITON and isinstance(x, torch.Tensor) and x.is_cuda:
        orig_shape = x.shape
        n_cols = orig_shape[-1]
        n_rows = x.numel() // n_cols
        x2 = x.contiguous().view(n_rows, n_cols)
        r2 = residual.contiguous().view(n_rows, n_cols)
        g2 = gate.contiguous().view(n_rows, n_cols)
        u2 = up.contiguous().view(n_rows, n_cols)
        w1 = weight.contiguous().view(n_cols)

        out = torch.empty_like(x2)
        h_out = torch.empty_like(x2)
        block_size = triton.next_power_of_2(n_cols)
        num_warps = 4 if block_size <= 2048 else (8 if block_size <= 4096 else 16)
        _fused_res_rmsnorm_swiglu_kernel[(n_rows,)](
            x2, r2, w1, g2, u2, out, h_out,
            x2.stride(0),
            N_COLS=n_cols,
            EPS=eps,
            BLOCK_SIZE=block_size,
            num_warps=num_warps,
        )
        return out.view(orig_shape), h_out.view(orig_shape)

    try:
        import torch
        import torch.nn.functional as F

        if isinstance(x, torch.Tensor):
            h = x + residual
            h_f32 = h.float()
            inv = torch.rsqrt(h_f32.pow(2).mean(dim=-1, keepdim=True) + eps)
            norm = (h_f32 * inv).to(x.dtype) * weight
            out = norm * (F.silu(gate.float()).to(x.dtype) * up)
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
