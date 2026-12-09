from __future__ import annotations

import argparse
import dataclasses
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from babb.eval.perf import measure_interleaved
from babb.registry import load_task

BENCH_TS = r'''import crypto from "node:crypto";
import { ensureIndexes, openDatabase } from "./src/db.ts";
import { getWorkspaceFeed, getWorkspaceSummary } from "./src/service.ts";

const dbPath = process.argv[2];
const db = openDatabase(dbPath);
ensureIndexes(db);

const outputs: unknown[] = [];
const t0 = performance.now();

for (let rep = 0; rep < 4; rep++) for (let ws = 1; ws <= 5; ws++) {
  outputs.push(getWorkspaceFeed(db, ws, { limit: 25, offset: 0 }));
  outputs.push(getWorkspaceFeed(db, ws, { status: "error", limit: 25, offset: 25 }));
  outputs.push(getWorkspaceFeed(db, ws, { limit: 25, offset: 100 }));
  outputs.push(getWorkspaceSummary(db, ws, 1700005000));
  outputs.push(getWorkspaceSummary(db, ws, 1700010000));
}

const ms = performance.now() - t0;
const serialized = JSON.stringify(outputs);
const checksum = crypto.createHash("sha256").update(serialized).digest("hex").slice(0, 16);

console.log("BABB_JSON_START");
console.log(JSON.stringify({ metric_ms: ms, checksum }));
console.log("BABB_JSON_END");
'''


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def _seed_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.executescript('''
      CREATE TABLE workspaces (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
      CREATE TABLE users (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, name TEXT NOT NULL);
      CREATE TABLE projects (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, name TEXT NOT NULL);
      CREATE TABLE events (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, project_id INTEGER NOT NULL, actor_id INTEGER NOT NULL, status TEXT NOT NULL, created_at INTEGER NOT NULL, payload TEXT NOT NULL);
      CREATE TABLE reactions (id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL, user_id INTEGER NOT NULL, kind TEXT NOT NULL);
    ''')
    for ws in range(1, 9):
        cur.execute("INSERT INTO workspaces VALUES (?, ?)", (ws, f"Workspace {ws}"))
    users = [(ws * 100 + u, ws, f"User_{ws}_{u}") for ws in range(1, 9) for u in range(1, 26)]
    cur.executemany("INSERT INTO users VALUES (?, ?, ?)", users)
    projects = [(ws * 100 + p, ws, f"Project_{ws}_{p}") for ws in range(1, 9) for p in range(1, 21)]
    cur.executemany("INSERT INTO projects VALUES (?, ?, ?)", projects)
    events = []
    reactions = []
    rid = 1
    statuses = ("ok", "ok", "ok", "warn", "error")
    for eid in range(1, 45001):
        ws = (eid % 8) + 1
        pid = ws * 100 + ((eid * 7) % 20) + 1
        uid = ws * 100 + ((eid * 13) % 25) + 1
        st = statuses[eid % 5]
        ts = 1700000000 + (eid % 15000)
        events.append((eid, ws, pid, uid, st, ts, f"payload-{eid}"))
        if eid % 3 == 0:
            reactions.append((rid, eid, uid, "up"))
            rid += 1
        if eid % 11 == 0:
            reactions.append((rid, eid, uid, "star"))
            rid += 1
    cur.executemany("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)", events)
    cur.executemany("INSERT INTO reactions VALUES (?, ?, ?, ?)", reactions)
    conn.commit()
    conn.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    base = Path(args.baseline)
    cand = Path(args.candidate)
    task = load_task(Path(args.task_json).parent)
    assert task.perf is not None
    if os.environ.get("BABB_PAIRED_TRIALS"):
        task.perf.paired_trials = int(os.environ["BABB_PAIRED_TRIALS"])

    t_res = subprocess.run(["node", "src/test.ts"], cwd=str(cand), capture_output=True, text=True, timeout=60)
    if t_res.returncode != 0:
        _emit({"correctness_passed": False, "error": f"src/test.ts failed: {t_res.stderr or t_res.stdout}"})
        return 0

    with tempfile.TemporaryDirectory(prefix="babb_api_perf_") as td:
        tdir = Path(td)
        seed_db = tdir / "seed.sqlite"
        _seed_db(seed_db)
        base_db = tdir / "base.sqlite"
        cand_db = tdir / "cand.sqlite"
        shutil.copy2(seed_db, base_db)
        shutil.copy2(seed_db, cand_db)

        (base / "_babb_bench.ts").write_text(BENCH_TS, encoding="utf-8")
        (cand / "_babb_bench.ts").write_text(BENCH_TS, encoding="utf-8")

        perf = measure_interleaved(
            ["node", "_babb_bench.ts", str(base_db)],
            ["node", "_babb_bench.ts", str(cand_db)],
            base,
            cand,
            task.perf,
            timeout=90,
        )
        _emit({
            "correctness_passed": True,
            "correctness_score": 100.0,
            "perf": dataclasses.asdict(perf),
            "summary": f"Exact JSON match (sha={perf.work_checksum}); {perf.baseline_median_ms:.1f}ms -> {perf.candidate_median_ms:.1f}ms ({perf.speedup:.2f}x)",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
