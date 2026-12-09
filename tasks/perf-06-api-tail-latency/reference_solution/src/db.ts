import { DatabaseSync } from "node:sqlite";

export function openDatabase(path: string): DatabaseSync {
  const db = new DatabaseSync(path);
  db.exec("PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL; PRAGMA temp_store = MEMORY; PRAGMA cache_size = -32000;");
  return db;
}

export function initSchema(db: DatabaseSync): void {
  db.exec(`
    CREATE TABLE IF NOT EXISTS workspaces (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, name TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, name TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, project_id INTEGER NOT NULL, actor_id INTEGER NOT NULL, status TEXT NOT NULL, created_at INTEGER NOT NULL, payload TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS reactions (id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL, user_id INTEGER NOT NULL, kind TEXT NOT NULL);
  `);
}

export function ensureIndexes(db: DatabaseSync): void {
  db.exec(`
    CREATE INDEX IF NOT EXISTS idx_events_ws_created ON events(workspace_id, created_at DESC, id DESC);
    CREATE INDEX IF NOT EXISTS idx_events_ws_status_created ON events(workspace_id, status, created_at DESC, id DESC);
    CREATE INDEX IF NOT EXISTS idx_events_ws_proj_created ON events(workspace_id, created_at, project_id, status, actor_id);
    CREATE INDEX IF NOT EXISTS idx_reactions_event ON reactions(event_id);
    CREATE INDEX IF NOT EXISTS idx_projects_ws ON projects(workspace_id, id);
  `);
}
