import type { DatabaseSync } from "node:sqlite";

export interface FeedOptions {
  status?: string;
  limit: number;
  offset: number;
}

export interface FeedItem {
  id: number;
  status: string;
  createdAt: number;
  payload: string;
  actorName: string;
  projectName: string;
  reactionCount: number;
}

export interface FeedResponse {
  totalMatching: number;
  items: FeedItem[];
}

export interface ProjectSummary {
  projectId: number;
  projectName: string;
  eventCount: number;
  errorCount: number;
  distinctActors: number;
}

export function getWorkspaceFeed(
  db: DatabaseSync,
  workspaceId: number,
  opts: FeedOptions,
): FeedResponse {
  const allRows = (
    opts.status
      ? db
          .prepare(
            "SELECT id, project_id, actor_id, status, created_at, payload FROM events WHERE workspace_id = ? AND status = ? ORDER BY created_at DESC, id DESC",
          )
          .all(workspaceId, opts.status)
      : db
          .prepare(
            "SELECT id, project_id, actor_id, status, created_at, payload FROM events WHERE workspace_id = ? ORDER BY created_at DESC, id DESC",
          )
          .all(workspaceId)
  ) as Array<{
    id: number;
    project_id: number;
    actor_id: number;
    status: string;
    created_at: number;
    payload: string;
  }>;

  const page = allRows.slice(opts.offset, opts.offset + opts.limit);
  const items: FeedItem[] = [];
  for (const row of page) {
    const actor = db.prepare("SELECT name FROM users WHERE id = ?").get(row.actor_id) as { name: string } | undefined;
    const project = db.prepare("SELECT name FROM projects WHERE id = ?").get(row.project_id) as { name: string } | undefined;
    const reacts = db.prepare("SELECT COUNT(*) as cnt FROM reactions WHERE event_id = ?").get(row.id) as { cnt: number };
    items.push({
      id: row.id,
      status: row.status,
      createdAt: row.created_at,
      payload: row.payload,
      actorName: actor?.name ?? "unknown",
      projectName: project?.name ?? "unknown",
      reactionCount: reacts.cnt,
    });
  }
  return { totalMatching: allRows.length, items };
}

export function getWorkspaceSummary(
  db: DatabaseSync,
  workspaceId: number,
  sinceEpoch: number,
): ProjectSummary[] {
  const projects = db
    .prepare("SELECT id, name FROM projects WHERE workspace_id = ? ORDER BY id ASC")
    .all(workspaceId) as Array<{ id: number; name: string }>;

  const out: ProjectSummary[] = [];
  for (const p of projects) {
    const events = db
      .prepare("SELECT actor_id, status FROM events WHERE workspace_id = ? AND project_id = ? AND created_at >= ?")
      .all(workspaceId, p.id, sinceEpoch) as Array<{ actor_id: number; status: string }>;
    let errorCount = 0;
    const actors = new Set<number>();
    for (const e of events) {
      if (e.status === "error") errorCount++;
      actors.add(e.actor_id);
    }
    if (events.length > 0) {
      out.push({
        projectId: p.id,
        projectName: p.name,
        eventCount: events.length,
        errorCount,
        distinctActors: actors.size,
      });
    }
  }
  out.sort((a, b) => b.eventCount - a.eventCount || a.projectId - b.projectId);
  return out;
}
