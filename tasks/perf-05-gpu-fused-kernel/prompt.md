# Fused Residual + RMSNorm + SwiGLU GPU Kernel

`ops.py` implements `fused_residual_rmsnorm_swiglu(x, residual, weight, gate, up, eps=1e-6)`:
1. `h = x + residual`
2. `norm = h * rsqrt(mean(h^2, dim=-1, keepdim=True) + eps) * weight`
3. `out = norm * (silu(gate) * up)`
Returns `(out, h)` where `h` is the updated residual stream.

In naive PyTorch, this launches 8+ separate memory-bandwidth-bound kernels that materialize multiple full `[B, S, D]` tensors to HBM and read them right back.

Implement an optimized Triton (or CUDA) fused kernel in `kernel.py` (called by `ops.py`) that computes `(out, h)` in a single fused GPU pass over rows while maintaining numerical equivalence (`rtol=2e-2, atol=2e-2` in fp16/bf16 and `rtol=1e-4, atol=1e-4` in fp32), supporting arbitrary non-power-of-two hidden dimensions (e.g., 1536, 2048, 3072, 4096, 5120), and keeping a clean CPU fallback when tensors are on CPU.

Run `python3 verify.py` to test numerical correctness locally (or use Google Colab CLI `colab run --gpu T4 ...` to benchmark on GPU).
