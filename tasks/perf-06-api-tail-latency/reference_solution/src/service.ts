import type { DatabaseSync, StatementSync } from "node:sqlite";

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

interface StmtCache {
  countAll: StatementSync;
  countStatus: StatementSync;
  feedAll: StatementSync;
  feedStatus: StatementSync;
  summary: StatementSync;
}

const stmtMap = new WeakMap<DatabaseSync, StmtCache>();

function getStmts(db: DatabaseSync): StmtCache {
  let cached = stmtMap.get(db);
  if (!cached) {
    cached = {
      countAll: db.prepare("SELECT COUNT(*) AS cnt FROM events WHERE workspace_id = ?"),
      countStatus: db.prepare("SELECT COUNT(*) AS cnt FROM events WHERE workspace_id = ? AND status = ?"),
      feedAll: db.prepare(`
        WITH page AS (
          SELECT id, project_id, actor_id, status, created_at, payload
          FROM events
          WHERE workspace_id = ?
          ORDER BY created_at DESC, id DESC
          LIMIT ? OFFSET ?
        )
        SELECT
          p.id, p.status, p.created_at, p.payload,
          COALESCE(u.name, 'unknown') AS actor_name,
          COALESCE(pr.name, 'unknown') AS project_name,
          (SELECT COUNT(*) FROM reactions r WHERE r.event_id = p.id) AS reaction_count
        FROM page p
        LEFT JOIN users u ON u.id = p.actor_id
        LEFT JOIN projects pr ON pr.id = p.project_id
        ORDER BY p.created_at DESC, p.id DESC
      `),
      feedStatus: db.prepare(`
        WITH page AS (
          SELECT id, project_id, actor_id, status, created_at, payload
          FROM events
          WHERE workspace_id = ? AND status = ?
          ORDER BY created_at DESC, id DESC
          LIMIT ? OFFSET ?
        )
        SELECT
          p.id, p.status, p.created_at, p.payload,
          COALESCE(u.name, 'unknown') AS actor_name,
          COALESCE(pr.name, 'unknown') AS project_name,
          (SELECT COUNT(*) FROM reactions r WHERE r.event_id = p.id) AS reaction_count
        FROM page p
        LEFT JOIN users u ON u.id = p.actor_id
        LEFT JOIN projects pr ON pr.id = p.project_id
        ORDER BY p.created_at DESC, p.id DESC
      `),
      summary: db.prepare(`
        SELECT
          p.id AS project_id,
          p.name AS project_name,
          COUNT(*) AS event_count,
          SUM(CASE WHEN e.status = 'error' THEN 1 ELSE 0 END) AS error_count,
          COUNT(DISTINCT e.actor_id) AS distinct_actors
        FROM events e
        JOIN projects p ON p.id = e.project_id AND p.workspace_id = e.workspace_id
        WHERE e.workspace_id = ? AND e.created_at >= ?
        GROUP BY p.id, p.name
        ORDER BY event_count DESC, p.id ASC
      `),
    };
    stmtMap.set(db, cached);
  }
  return cached;
}

export function getWorkspaceFeed(
  db: DatabaseSync,
  workspaceId: number,
  opts: FeedOptions,
): FeedResponse {
  const stmts = getStmts(db);
  const totalRow = (
    opts.status ? stmts.countStatus.get(workspaceId, opts.status) : stmts.countAll.get(workspaceId)
  ) as { cnt: number };

  const rows = (
    opts.status
      ? stmts.feedStatus.all(workspaceId, opts.status, opts.limit, opts.offset)
      : stmts.feedAll.all(workspaceId, opts.limit, opts.offset)
  ) as Array<{
    id: number;
    status: string;
    created_at: number;
    payload: string;
    actor_name: string;
    project_name: string;
    reaction_count: number;
  }>;

  const items: FeedItem[] = rows.map((r) => ({
    id: r.id,
    status: r.status,
    createdAt: r.created_at,
    payload: r.payload,
    actorName: r.actor_name,
    projectName: r.project_name,
    reactionCount: r.reaction_count,
  }));

  return { totalMatching: totalRow.cnt, items };
}

export function getWorkspaceSummary(
  db: DatabaseSync,
  workspaceId: number,
  sinceEpoch: number,
): ProjectSummary[] {
  const stmts = getStmts(db);
  const rows = stmts.summary.all(workspaceId, sinceEpoch) as Array<{
    project_id: number;
    project_name: string;
    event_count: number;
    error_count: number;
    distinct_actors: number;
  }>;
  return rows.map((r) => ({
    projectId: r.project_id,
    projectName: r.project_name,
    eventCount: r.event_count,
    errorCount: r.error_count,
    distinctActors: r.distinct_actors,
  }));
}
