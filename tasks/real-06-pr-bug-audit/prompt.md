# Adversarial PR Code Review

Inspect `pr_files/` — a pull request touching 10 small production functions across Python, TypeScript, and Go. Some files contain real, high-severity correctness or security bugs; others are completely clean decoy changes.

Write your review findings to `audit.json` in the workspace root using this exact schema:

```json
{
  "findings": [
    {
      "file": "pr_files/auth_token.ts",
      "bug_class": "short snake_case tag",
      "explanation": "Concrete explanation of the defect and failure mode."
    }
  ]
}
```

Rules:
- Report ONLY genuine high-severity bugs (security vulnerabilities, data corruption, resource leaks, broken auth/logic).
- Do NOT pad the list with style nits or report clean files — false positives hurt your Precision and F1 score just as much as missed bugs hurt Recall.
