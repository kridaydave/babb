from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_files",
        "description": "List files in the workspace (relative paths, excluding build artifacts).",
        "parameters": {
            "type": "object",
            "properties": {
                "subdir": {"type": "string", "description": "Optional relative subdirectory to list."}
            },
        },
    },
    {
        "name": "read_file",
        "description": "Read a file inside the workspace with optional 1-based line range.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative file path inside the workspace."},
                "offset": {"type": "integer", "description": "1-based start line (default 1)."},
                "limit": {"type": "integer", "description": "Max lines to read (default 250)."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "Create or overwrite a file inside the workspace.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative file path inside the workspace."},
                "content": {"type": "string", "description": "Full file content."},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "Replace an exact unique string in an existing file inside the workspace.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative file path."},
                "old_string": {"type": "string", "description": "Exact text to replace."},
                "new_string": {"type": "string", "description": "Replacement text."},
                "replace_all": {"type": "boolean", "description": "Replace all occurrences (default false)."},
            },
            "required": ["path", "old_string", "new_string"],
        },
    },
    {
        "name": "grep",
        "description": "Search for a regex pattern across workspace text files.",
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Regular expression pattern."},
                "subdir": {"type": "string", "description": "Optional subdirectory to restrict search."},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "run_bash",
        "description": "Run a bash command inside the task workspace directory (for building, testing, profiling).",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to execute."},
                "timeout": {"type": "integer", "description": "Timeout in seconds (default 60, max 180)."},
            },
            "required": ["command"],
        },
    },
    {
        "name": "finish",
        "description": "Call when the task is complete and verified.",
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Short summary of what was changed and verified."},
            },
            "required": ["summary"],
        },
    },
]

SKIP_DIRS = {"target", "node_modules", "__pycache__", ".git", "dist", "build"}


class WorkspaceSandbox:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _safe_path(self, rel: str) -> Path:
        candidate = (self.root / rel).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise PermissionError(f"Path escapes workspace sandbox: {rel}") from exc
        return candidate

    def execute(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        try:
            if name == "finish":
                return f"Finished: {args.get('summary', '')}", True
            if name == "list_files":
                base = self._safe_path(args.get("subdir", "."))
                rows: list[str] = []
                for p in sorted(base.rglob("*")):
                    if not p.is_file():
                        continue
                    rel_parts = p.relative_to(self.root).parts
                    if any(part in SKIP_DIRS for part in rel_parts):
                        continue
                    rows.append(p.relative_to(self.root).as_posix())
                return "\n".join(rows[:400]) or "(empty)", False
            if name == "read_file":
                p = self._safe_path(args["path"])
                if not p.exists():
                    return f"Error: file not found: {args['path']}", False
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
                offset = max(1, int(args.get("offset", 1)))
                limit = max(1, min(600, int(args.get("limit", 250))))
                chunk = lines[offset - 1 : offset - 1 + limit]
                numbered = [f"{offset + i}: {line}" for i, line in enumerate(chunk)]
                suffix = f"\n... ({len(lines) - (offset - 1 + len(chunk))} more lines)" if offset - 1 + len(chunk) < len(lines) else ""
                return "\n".join(numbered) + suffix, False
            if name == "write_file":
                p = self._safe_path(args["path"])
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(args["content"], encoding="utf-8")
                return f"Wrote {len(args['content'])} bytes to {args['path']}", False
            if name == "edit_file":
                p = self._safe_path(args["path"])
                if not p.exists():
                    return f"Error: file not found: {args['path']}", False
                text = p.read_text(encoding="utf-8")
                old = args["old_string"]
                new = args["new_string"]
                count = text.count(old)
                if count == 0:
                    return "Error: old_string not found in file", False
                if count > 1 and not args.get("replace_all", False):
                    return f"Error: old_string matched {count} times; provide more context or set replace_all=true", False
                updated = text.replace(old, new) if args.get("replace_all", False) else text.replace(old, new, 1)
                p.write_text(updated, encoding="utf-8")
                return f"Edited {args['path']} ({count if args.get('replace_all') else 1} replacement(s))", False
            if name == "grep":
                base = self._safe_path(args.get("subdir", "."))
                rx = re.compile(args["pattern"])
                hits: list[str] = []
                for p in sorted(base.rglob("*")):
                    if not p.is_file():
                        continue
                    rel_parts = p.relative_to(self.root).parts
                    if any(part in SKIP_DIRS for part in rel_parts):
                        continue
                    try:
                        lines = p.read_text(encoding="utf-8").splitlines()
                    except UnicodeDecodeError:
                        continue
                    for idx, line in enumerate(lines, 1):
                        if rx.search(line):
                            hits.append(f"{p.relative_to(self.root).as_posix()}:{idx}: {line[:180]}")
                            if len(hits) >= 120:
                                return "\n".join(hits) + "\n... (truncated)", False
                return "\n".join(hits) or "(no matches)", False
            if name == "run_bash":
                cmd = args["command"]
                timeout = max(5, min(180, int(args.get("timeout", 60))))
                proc = subprocess.run(
                    ["bash", "-lc", cmd],
                    cwd=str(self.root),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    env={k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")},
                )
                combined = f"exit_code={proc.returncode}\n"
                if proc.stdout:
                    combined += f"STDOUT:\n{proc.stdout}\n"
                if proc.stderr:
                    combined += f"STDERR:\n{proc.stderr}\n"
                if len(combined) > 12000:
                    combined = combined[:6000] + "\n... [truncated] ...\n" + combined[-5000:]
                return combined, False
            return f"Error: unknown tool '{name}'", False
        except subprocess.TimeoutExpired:
            return "Error: command timed out", False
        except Exception as exc:
            return f"Error: {type(exc).__name__}: {exc}", False
