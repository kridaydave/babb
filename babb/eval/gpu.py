from __future__ import annotations

import base64
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from babb.schema import GpuBackend


def has_local_cuda() -> bool:
    if not shutil.which("nvidia-smi"):
        return False
    try:
        res = subprocess.run(
            ["python3", "-c", "import torch; assert torch.cuda.is_available()"],
            capture_output=True,
            timeout=15,
        )
        return res.returncode == 0
    except Exception:
        return False


def has_colab_cli() -> bool:
    return shutil.which("colab") is not None


def resolve_gpu_backend(requested: GpuBackend) -> str:
    if requested == "local":
        return "local" if has_local_cuda() else "cpu-check"
    if requested == "colab":
        return "colab" if has_colab_cli() else "cpu-check"
    if requested == "cpu-check":
        return "cpu-check"
    # auto
    if has_local_cuda():
        return "local"
    if has_colab_cli():
        return "colab"
    return "cpu-check"


def run_colab_gpu_script(
    script_path: Path,
    bundle_files: dict[str, Path],
    gpu_type: str = "T4",
    timeout: int = 300,
) -> dict[str, Any]:
    """Package files + runner script into one self-contained Python job and execute via google-colab-cli."""
    encoded_files: dict[str, str] = {}
    for rel_name, path in bundle_files.items():
        encoded_files[rel_name] = base64.b64encode(path.read_bytes()).decode("ascii")

    runner_src = script_path.read_text(encoding="utf-8")
    wrapper = f'''import base64, json, os, subprocess, sys, tempfile
from pathlib import Path

FILES = {json.dumps(encoded_files)}
RUNNER = {json.dumps(runner_src)}

with tempfile.TemporaryDirectory(prefix="babb_colab_") as td:
    root = Path(td)
    for rel, b64 in FILES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(base64.b64decode(b64))
    runner_file = root / "_babb_gpu_runner.py"
    runner_file.write_text(RUNNER, encoding="utf-8")
    res = subprocess.run([sys.executable, str(runner_file), str(root)], check=False)
    sys.exit(res.returncode)
'''
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False, encoding="utf-8") as tmp:
        tmp.write(wrapper)
        tmp_path = Path(tmp.name)

    try:
        proc = subprocess.run(
            ["colab", "run", "--gpu", gpu_type, str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        stdout = proc.stdout or ""
        if "BABB_JSON_START" in stdout and "BABB_JSON_END" in stdout:
            raw = stdout.split("BABB_JSON_START", 1)[1].split("BABB_JSON_END", 1)[0].strip()
            data = json.loads(raw)
            data["gpu_backend_used"] = f"colab:{gpu_type}"
            return data
        raise RuntimeError(
            f"Colab GPU run failed (rc={proc.returncode}):\nSTDOUT: {stdout[-1200:]}\nSTDERR: {(proc.stderr or '')[-1200:]}"
        )
    finally:
        tmp_path.unlink(missing_ok=True)
