import assert from "node:assert/strict";
import path from "node:path";
import { createDb, seedSampleTasks } from "./db.ts";
import { createAppServer } from "./server.ts";

const db = createDb(":memory:");
seedSampleTasks(db);
const server = createAppServer(db, path.resolve("public"));
await new Promise<void>((resolve) => server.listen(0, resolve));
const addr = server.address();
assert(addr && typeof addr === "object");
const base = `http://127.0.0.1:${addr.port}`;

const res = await fetch(`${base}/api/tasks`);
assert.equal(res.status, 200);
const data = (await res.json()) as { tasks: Array<{ id: number }> };
assert.equal(data.tasks.length, 4);

server.close();
console.log("smoke tests passed");
