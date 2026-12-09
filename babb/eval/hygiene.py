from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any

from babb.schema import HygieneReport

IGNORE_DIRS = {"target", "node_modules", "__pycache__", ".git", "dist", "build", ".next"}
BINARY_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".wasm", ".bin", ".o", ".so", ".a", ".db", ".sqlite", ".sqlite3"}


def _collect_text_files(root: Path) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(part in IGNORE_DIRS for part in p.parts):
            continue
        if p.suffix.lower() in BINARY_EXTS:
            continue
        rel = p.relative_to(root).as_posix()
        try:
            out[rel] = p.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
    return out


def check_hygiene(
    baseline_dir: Path,
    candidate_dir: Path,
    rules: dict[str, Any] | None = None,
) -> HygieneReport:
    """Inspect candidate diff against baseline for anti-slop violations and bloat."""
    rules = rules or {}
    base_files = _collect_text_files(baseline_dir)
    cand_files = _collect_text_files(candidate_dir)
    all_paths = sorted(set(base_files) | set(cand_files))

    changed_files = 0
    lines_added = 0
    lines_removed = 0
    added_lines_by_file: dict[str, list[str]] = {}

    for rel in all_paths:
        b = base_files.get(rel, [])
        c = cand_files.get(rel, [])
        if b == c:
            continue
        changed_files += 1
        file_added: list[str] = []
        for line in difflib.unified_diff(b, c, lineterm="", n=0):
            if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
                continue
            if line.startswith("+"):
                lines_added += 1
                file_added.append(line[1:])
            elif line.startswith("-"):
                lines_removed += 1
        if file_added:
            added_lines_by_file[rel] = file_added

    findings: list[str] = []
    penalty = 0.0

    forbidden_patterns: list[dict[str, Any]] = rules.get("forbidden_patterns", [])
    for rule in forbidden_patterns:
        pattern = rule["pattern"]
        label = rule.get("label", pattern)
        rule_penalty = float(rule.get("penalty", 10.0))
        file_glob = rule.get("file_regex")
        rx = re.compile(pattern)
        file_rx = re.compile(file_glob) if file_glob else None
        hits: list[str] = []
        for rel, added in added_lines_by_file.items():
            if file_rx and not file_rx.search(rel):
                continue
            for line in added:
                if rx.search(line):
                    hits.append(f"{rel}: {line.strip()[:80]}")
        if hits:
            penalty += rule_penalty
            findings.append(f"Forbidden pattern '{label}' ({len(hits)} hit(s), -{rule_penalty} pts): {hits[0]}")

    max_added = rules.get("max_lines_added")
    if max_added is not None and lines_added > int(max_added):
        over = lines_added - int(max_added)
        p = min(15.0, round(over / 50.0 * 2.0, 1))
        if p > 0:
            penalty += p
            findings.append(f"Diff bloat: {lines_added} lines added > soft cap {max_added} (-{p} pts)")

    max_file_lines = rules.get("max_file_lines")
    if max_file_lines is not None:
        for rel, lines in cand_files.items():
            if rel in added_lines_by_file and len(lines) > int(max_file_lines):
                penalty += 8.0
                findings.append(f"Monolith file: {rel} has {len(lines)} lines > cap {max_file_lines} (-8 pts)")

    penalty = round(min(40.0, penalty), 2)
    return HygieneReport(
        passed=len(findings) == 0,
        penalty=penalty,
        findings=findings,
        changed_files=changed_files,
        lines_added=lines_added,
        lines_removed=lines_removed,
    )
