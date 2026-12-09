# Production SaaS API Tail-Latency Optimization

This TypeScript service (`src/service.ts`, `src/db.ts`) powers two endpoints on a multi-tenant SQLite database (`workspaces`, `users`, `projects`, `events`, `reactions`):
1. `getWorkspaceFeed(db, workspaceId, { status?, limit, offset })`: returns paginated events enriched with `actorName`, `projectName`, `reactionCount`, and `totalMatching`.
2. `getWorkspaceSummary(db, workspaceId, sinceEpoch)`: returns per-project event totals, error counts, and distinct active actor counts since `sinceEpoch`.

It passes `node src/test.ts`, but p99 latency spikes past 1.5s on realistic multi-tenant databases because of N+1 query storms, missing indexes, and repeated full-table scans.

Optimize `src/db.ts` and `src/service.ts` (you may add indexes inside `ensureIndexes(db)` and rewrite queries) while keeping the exact function signatures and byte-identical JSON outputs. Do not weaken TypeScript types (`any` / `@ts-ignore`).
