import { DatabaseSync } from "node:sqlite";

export type TaskStatus = "todo" | "in_progress" | "done";
export type TaskPriority = "low" | "medium" | "high";

export interface TaskRow {
  id: number;
  title: string;
  status: TaskStatus;
  priority: TaskPriority;
  assignee: string;
  updated_at: number;
}

export interface ViewFilters {
  status?: string;
  assignee?: string;
  priority?: string;
  q?: string;
}

export interface SavedView {
  id: number;
  name: string;
  filters: ViewFilters;
  created_at: number;
}

export function createDb(path = ":memory:"): DatabaseSync {
  const db = new DatabaseSync(path);
  db.exec(`
    CREATE TABLE IF NOT EXISTS tasks (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      title TEXT NOT NULL,
      status TEXT NOT NULL CHECK(status IN ('todo','in_progress','done')),
      priority TEXT NOT NULL CHECK(priority IN ('low','medium','high')),
      assignee TEXT NOT NULL,
      updated_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS saved_views (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      filters_json TEXT NOT NULL,
      created_at INTEGER NOT NULL
    );
  `);
  return db;
}

export function seedSampleTasks(db: DatabaseSync): void {
  const cnt = db.prepare("SELECT COUNT(*) as c FROM tasks").get() as { c: number };
  if (cnt.c > 0) return;
  const now = Date.now();
  const ins = db.prepare(
    "INSERT INTO tasks (title, status, priority, assignee, updated_at) VALUES (?, ?, ?, ?, ?)",
  );
  ins.run("Fix login redirect loop", "todo", "high", "alice", now);
  ins.run("Optimize SQLite feed query", "in_progress", "high", "bob", now);
  ins.run("Polish dark mode contrast", "done", "low", "alice", now);
  ins.run("Add webhook retry backoff", "todo", "medium", "carol", now);
}
