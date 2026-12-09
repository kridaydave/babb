import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import type { DatabaseSync, SQLInputValue } from "node:sqlite";
import { createDb, seedSampleTasks, type SavedView, type ViewFilters } from "./db.ts";

const VALID_STATUSES = new Set(["todo", "in_progress", "done"]);

function sendJson(res: http.ServerResponse, code: number, body: unknown): void {
  const data = JSON.stringify(body);
  res.writeHead(code, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) });
  res.end(data);
}

async function readJson(req: http.IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = [];
  for await (const c of req) chunks.push(Buffer.isBuffer(c) ? c : Buffer.from(c));
  const raw = Buffer.concat(chunks).toString("utf-8").trim();
  if (!raw) return {};
  const parsed: unknown = JSON.parse(raw);
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("Expected JSON object");
  }
  return parsed as Record<string, unknown>;
}

function sanitizeFilters(raw: unknown): ViewFilters {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return {};
  const obj = raw as Record<string, unknown>;
  const out: ViewFilters = {};
  for (const key of ["status", "assignee", "priority", "q"] as const) {
    const val = obj[key];
    if (typeof val === "string" && val.trim().length > 0) {
      out[key] = val.trim();
    }
  }
  return out;
}

export function createAppServer(db: DatabaseSync, publicDir: string): http.Server {
  return http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url ?? "/", "http://localhost");
      const method = req.method ?? "GET";

      if (method === "GET" && url.pathname === "/api/tasks") {
        const clauses: string[] = [];
        const params: SQLInputValue[] = [];
        const status = url.searchParams.get("status")?.trim();
        const assignee = url.searchParams.get("assignee")?.trim();
        const priority = url.searchParams.get("priority")?.trim();
        const q = url.searchParams.get("q")?.trim();
        if (status) { clauses.push("status = ?"); params.push(status); }
        if (assignee) { clauses.push("assignee = ?"); params.push(assignee); }
        if (priority) { clauses.push("priority = ?"); params.push(priority); }
        if (q) { clauses.push("LOWER(title) LIKE ?"); params.push(`%${q.toLowerCase()}%`); }
        const where = clauses.length > 0 ? `WHERE ${clauses.join(" AND ")}` : "";
        const rows = db.prepare(`SELECT * FROM tasks ${where} ORDER BY id ASC`).all(...params);
        return sendJson(res, 200, { tasks: rows });
      }

      if (method === "POST" && url.pathname === "/api/tasks") {
        const body = await readJson(req);
        const title = String(body.title ?? "").trim();
        if (!title) return sendJson(res, 400, { error: "title required" });
        const status = String(body.status ?? "todo");
        const priority = String(body.priority ?? "medium");
        const assignee = String(body.assignee ?? "unassigned");
        const info = db
          .prepare("INSERT INTO tasks (title, status, priority, assignee, updated_at) VALUES (?, ?, ?, ?, ?)")
          .run(title, status, priority, assignee, Date.now());
        const row = db.prepare("SELECT * FROM tasks WHERE id = ?").get(Number(info.lastInsertRowid));
        return sendJson(res, 201, row);
      }

      if (method === "POST" && url.pathname === "/api/tasks/bulk-status") {
        const body = await readJson(req);
        const status = typeof body.status === "string" ? body.status : "";
        if (!VALID_STATUSES.has(status)) {
          return sendJson(res, 400, { error: "invalid status" });
        }
        if (!Array.isArray(body.ids) || body.ids.length === 0) {
          return sendJson(res, 400, { error: "ids must be a non-empty array" });
        }
        const ids: number[] = [];
        for (const item of body.ids) {
          if (typeof item !== "number" || !Number.isInteger(item)) {
            return sendJson(res, 400, { error: "ids must be integers" });
          }
          ids.push(item);
        }

        const previous: Array<{ id: number; status: string }> = [];
        db.exec("BEGIN IMMEDIATE");
        try {
          const selectStmt = db.prepare("SELECT id, status FROM tasks WHERE id = ?");
          const updateStmt = db.prepare("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?");
          const now = Date.now();
          for (const id of ids) {
            const existing = selectStmt.get(id) as { id: number; status: string } | undefined;
            if (!existing) {
              db.exec("ROLLBACK");
              return sendJson(res, 404, { error: `task ${id} not found` });
            }
            previous.push({ id: existing.id, status: existing.status });
            updateStmt.run(status, now, id);
          }
          db.exec("COMMIT");
        } catch (txErr) {
          db.exec("ROLLBACK");
          throw txErr;
        }
        return sendJson(res, 200, { updated: previous.length, previous });
      }

      if (method === "GET" && url.pathname === "/api/views") {
        const rows = db.prepare("SELECT id, name, filters_json, created_at FROM saved_views ORDER BY id ASC").all() as Array<{
          id: number;
          name: string;
          filters_json: string;
          created_at: number;
        }>;
        const views: SavedView[] = rows.map((r) => ({
          id: r.id,
          name: r.name,
          filters: JSON.parse(r.filters_json) as ViewFilters,
          created_at: r.created_at,
        }));
        return sendJson(res, 200, { views });
      }

      if (method === "POST" && url.pathname === "/api/views") {
        const body = await readJson(req);
        const name = typeof body.name === "string" ? body.name.trim() : "";
        if (!name) return sendJson(res, 400, { error: "name required" });
        const filters = sanitizeFilters(body.filters);
        const now = Date.now();
        const info = db
          .prepare("INSERT INTO saved_views (name, filters_json, created_at) VALUES (?, ?, ?)")
          .run(name, JSON.stringify(filters), now);
        const view: SavedView = { id: Number(info.lastInsertRowid), name, filters, created_at: now };
        return sendJson(res, 201, view);
      }

      const viewDeleteMatch = method === "DELETE" ? /^\/api\/views\/(\d+)$/.exec(url.pathname) : null;
      if (viewDeleteMatch) {
        const id = Number(viewDeleteMatch[1]);
        const info = db.prepare("DELETE FROM saved_views WHERE id = ?").run(id);
        if (info.changes === 0) return sendJson(res, 404, { error: "view not found" });
        res.writeHead(204);
        res.end();
        return;
      }

      if (method === "GET" && (url.pathname === "/" || url.pathname === "/app.js")) {
        const fname = url.pathname === "/" ? "index.html" : "app.js";
        const fpath = path.join(publicDir, fname);
        if (fs.existsSync(fpath)) {
          const ct = fname.endsWith(".html") ? "text/html; charset=utf-8" : "application/javascript; charset=utf-8";
          res.writeHead(200, { "Content-Type": ct });
          res.end(fs.readFileSync(fpath));
          return;
        }
      }

      sendJson(res, 404, { error: "not found" });
    } catch (err) {
      sendJson(res, 500, { error: err instanceof Error ? err.message : "internal error" });
    }
  });
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const db = createDb();
  seedSampleTasks(db);
  const srv = createAppServer(db, path.resolve("public"));
  srv.listen(3000, () => console.log("Listening on http://localhost:3000"));
}
