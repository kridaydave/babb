from __future__ import annotations

from kernel import fused_residual_rmsnorm_swiglu_impl


def fused_residual_rmsnorm_swiglu(x, residual, weight, gate, up, eps: float = 1e-6):
    return fused_residual_rmsnorm_swiglu_impl(x, residual, weight, gate, up, eps=eps)
