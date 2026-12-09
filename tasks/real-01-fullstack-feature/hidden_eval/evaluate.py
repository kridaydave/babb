from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

VERIFY_TS = r'''import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createDb, seedSampleTasks } from "./src/db.ts";
import { createAppServer } from "./src/server.ts";

const checks: Array<{ name: string; ok: boolean; err?: string }> = [];

async function runCheck(name: string, fn: () => Promise<void>) {
  try {
    await fn();
    checks.push({ name, ok: true });
  } catch (e) {
    checks.push({ name, ok: false, err: e instanceof Error ? e.message : String(e) });
  }
}

const db = createDb(":memory:");
seedSampleTasks(db);
const server = createAppServer(db, path.resolve("public"));
await new Promise<void>((r) => server.listen(0, r));
const addr = server.address();
assert(addr && typeof addr === "object");
const base = `http://127.0.0.1:${addr.port}`;

await runCheck("combinable_filters", async () => {
  const r1 = await fetch(`${base}/api/tasks?status=todo&assignee=alice&priority=high&q=LOGIN`);
  assert.equal(r1.status, 200);
  const d1 = (await r1.json()) as { tasks: Array<{ title: string }> };
  assert.equal(d1.tasks.length, 1);
  assert.equal(d1.tasks[0].title, "Fix login redirect loop");

  const r2 = await fetch(`${base}/api/tasks?status=todo&assignee=bob`);
  const d2 = (await r2.json()) as { tasks: unknown[] };
  assert.equal(d2.tasks.length, 0);
});

await runCheck("saved_views_crud", async () => {
  const bad = await fetch(`${base}/api/views`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "   ", filters: { status: "todo" } }),
  });
  assert.equal(bad.status, 400);

  const created = await fetch(`${base}/api/views`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "High Priority Todo", filters: { status: "todo", priority: "high" } }),
  });
  assert.equal(created.status, 201);
  const v = (await created.json()) as { id: number; name: string; filters: { status: string; priority: string } };
  assert.equal(v.name, "High Priority Todo");
  assert.equal(v.filters.status, "todo");

  const list = await fetch(`${base}/api/views`);
  const ld = (await list.json()) as { views: Array<{ id: number }> };
  assert(ld.views.some((x) => x.id === v.id));

  const del = await fetch(`${base}/api/views/${v.id}`, { method: "DELETE" });
  assert.equal(del.status, 204);
  const del2 = await fetch(`${base}/api/views/${v.id}`, { method: "DELETE" });
  assert.equal(del2.status, 404);
});

await runCheck("atomic_bulk_rollback", async () => {
  // Task 1 is todo, task 9999 does not exist -> MUST rollback task 1!
  const fail = await fetch(`${base}/api/tasks/bulk-status`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids: [1, 9999], status: "done" }),
  });
  assert.equal(fail.status, 404);
  const afterFail = (await (await fetch(`${base}/api/tasks`)).json()) as { tasks: Array<{ id: number; status: string }> };
  const t1 = afterFail.tasks.find((t) => t.id === 1);
  assert.equal(t1?.status, "todo", "Rollback failed: task 1 was modified despite missing task 9999!");

  const badStatus = await fetch(`${base}/api/tasks/bulk-status`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids: [1], status: "invalid_status" }),
  });
  assert.equal(badStatus.status, 400);
});

await runCheck("atomic_bulk_success_and_undo_payload", async () => {
  const ok = await fetch(`${base}/api/tasks/bulk-status`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids: [2, 1], status: "done" }),
  });
  assert.equal(ok.status, 200);
  const body = (await ok.json()) as { updated: number; previous: Array<{ id: number; status: string }> };
  assert.equal(body.updated, 2);
  assert.deepEqual(body.previous, [{ id: 2, status: "in_progress" }, { id: 1, status: "todo" }]);
});

await runCheck("frontend_wiring", async () => {
  const js = fs.readFileSync(path.resolve("public/app.js"), "utf-8");
  const html = fs.readFileSync(path.resolve("public/index.html"), "utf-8");
  assert(js.includes("URLSearchParams"), "app.js must sync filters with URLSearchParams");
  assert(js.includes("/api/views"), "app.js must call /api/views");
  assert(js.includes("/api/tasks/bulk-status"), "app.js must call /api/tasks/bulk-status");
  assert(/undo/i.test(js) && /undo/i.test(html), "UI must wire Undo support");
});

server.close();
console.log("BABB_JSON_START");
console.log(JSON.stringify({ checks }));
console.log("BABB_JSON_END");
'''


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    cand = Path(args.candidate)
    vfile = cand / "_babb_verify.ts"
    vfile.write_text(VERIFY_TS, encoding="utf-8")
    proc = subprocess.run(["node", str(vfile)], cwd=str(cand), capture_output=True, text=True, timeout=60)
    if "BABB_JSON_START" not in (proc.stdout or ""):
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": (proc.stderr or proc.stdout)[-1000:]})
        return 0
    data = json.loads(proc.stdout.split("BABB_JSON_START", 1)[1].split("BABB_JSON_END", 1)[0].strip())
    checks = data["checks"]
    passed = sum(1 for c in checks if c["ok"])
    all_ok = passed == len(checks)
    score = round(passed / len(checks) * 100.0, 2)
    failed_msgs = [f"{c['name']}: {c.get('err')}" for c in checks if not c["ok"]]
    _emit({
        "correctness_passed": all_ok,
        "correctness_score": score,
        "summary": f"{passed}/{len(checks)} behavioral checks passed" + (f" ({'; '.join(failed_msgs)})" if failed_msgs else ""),
        "details": {"checks": checks},
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
