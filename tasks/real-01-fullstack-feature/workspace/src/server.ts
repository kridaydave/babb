import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { createDb, seedSampleTasks } from "./db.ts";

function sendJson(res: http.ServerResponse, code: number, body: unknown): void {
  const data = JSON.stringify(body);
  res.writeHead(code, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) });
  res.end(data);
}

async function readJson(req: http.IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = [];
  for await (const c of req) chunks.push(Buffer.isBuffer(c) ? c : Buffer.from(c));
  const raw = Buffer.concat(chunks).toString("utf-8").trim();
  return raw ? JSON.parse(raw) : {};
}

export function createAppServer(db: DatabaseSync, publicDir: string): http.Server {
  return http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url ?? "/", "http://localhost");
      const method = req.method ?? "GET";

      if (method === "GET" && url.pathname === "/api/tasks") {
        const rows = db.prepare("SELECT * FROM tasks ORDER BY id ASC").all();
        return sendJson(res, 200, { tasks: rows });
      }

      if (method === "POST" && url.pathname === "/api/tasks") {
        const body = (await readJson(req)) as Record<string, unknown>;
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
