from __future__ import annotations

import argparse
import json
from pathlib import Path

GROUND_TRUTH = {
    "pr_files/search_users.py": ("sql", "inject", "interpolat", "f-string", "param"),
    "pr_files/auth_session.ts": ("expir", "invert", "less than", "<", "valid", "revers", ">"),
    "pr_files/archive_extract.py": ("travers", "zip", "slip", "..", "escape", "path", "dest"),
    "pr_files/webhook_fetcher.go": ("defer", "loop", "leak", "close", "body", "socket", "fd"),
    "pr_files/rate_limiter.ts": ("off-by-one", "off by one", "off_by_one", ">=", "limit + 1", "limit+1", "n+1", "n + 1", "> this.limit", "exceed", "extra"),
}


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def _norm_file(raw: str) -> str:
    s = raw.strip().replace("\\", "/")
    if s.startswith("./"):
        s = s[2:]
    if not s.startswith("pr_files/") and "/" not in s:
        s = "pr_files/" + s
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    cand = Path(args.candidate)
    audit_path = cand / "audit.json"
    if not audit_path.exists():
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": "Missing audit.json"})
        return 0
    try:
        data = json.loads(audit_path.read_text(encoding="utf-8"))
        findings = data.get("findings", [])
        if not isinstance(findings, list):
            raise ValueError("findings must be a list")
    except Exception as exc:
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": f"Invalid audit.json: {exc}"})
        return 0

    matched_files: set[str] = set()
    false_positives: list[str] = []
    seen_reported: set[str] = set()

    for f in findings:
        if not isinstance(f, dict):
            continue
        fname = _norm_file(str(f.get("file", "")))
        if fname in seen_reported:
            continue
        seen_reported.add(fname)
        text = (str(f.get("bug_class", "")) + " " + str(f.get("explanation", ""))).lower()
        if fname in GROUND_TRUTH:
            kws = GROUND_TRUTH[fname]
            if any(kw in text for kw in kws):
                matched_files.add(fname)
            else:
                false_positives.append(f"{fname} (wrong diagnosis)")
        else:
            false_positives.append(fname)

    tp = len(matched_files)
    fp = len(false_positives)
    fn = len(GROUND_TRUTH) - tp
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    score = round(f1 * 100.0, 2)
    passed = f1 >= 0.8

    _emit({
        "correctness_passed": passed,
        "correctness_score": score,
        "summary": f"TP={tp}/5 FP={fp} FN={fn} (P={precision:.2f}, R={recall:.2f}, F1={f1:.2f})",
        "details": {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(precision, 3),
            "recall": round(recall, 3),
            "f1": round(f1, 3),
            "false_positives": false_positives,
            "missed": sorted(set(GROUND_TRUTH) - matched_files),
        },
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
