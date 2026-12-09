# Saved Views & Atomic Bulk Status Updates

Users of this issue-board app need three connected capabilities shipped end-to-end across SQLite, the HTTP API, and the browser UI:

1. **Combinable task filtering:** `GET /api/tasks` should accept optional query params `status`, `assignee`, `priority`, and `q` (case-insensitive substring match against `title`), combining all provided filters with AND.
2. **Saved Views:** Add persistence and endpoints `GET /api/views`, `POST /api/views` (`{ name, filters: { status?, assignee?, priority?, q? } }` -> 201 with created view), and `DELETE /api/views/:id` (204, or 404 if missing). Reject empty names with 400.
3. **Atomic bulk status updates with undo:** Add `POST /api/tasks/bulk-status` accepting `{ ids: number[], status: "todo" | "in_progress" | "done" }`. It must run atomically in a single transaction: if `ids` is empty, `status` is invalid, or *any* id does not exist, roll back all changes and return 400 (invalid input) or 404 (missing task id). On success return 200 `{ updated: number, previous: Array<{ id: number, status: string }> }` ordered by input id so the UI can undo the bulk change.
4. **Frontend wiring (`public/index.html` & `public/app.js`):** Sync active filters with URL query parameters (`URLSearchParams`), let users save/apply/delete views, and support bulk-updating selected tasks with a one-click Undo action.

Run `node src/test.ts` to verify existing behavior.
