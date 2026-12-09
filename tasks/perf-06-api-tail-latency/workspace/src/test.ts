import assert from "node:assert/strict";
import { ensureIndexes, initSchema, openDatabase } from "./db.ts";
import { getWorkspaceFeed, getWorkspaceSummary } from "./service.ts";

const db = openDatabase(":memory:");
initSchema(db);
ensureIndexes(db);

db.exec(`
  INSERT INTO workspaces VALUES (1, 'Acme');
  INSERT INTO users VALUES (10, 1, 'Alice'), (11, 1, 'Bob');
  INSERT INTO projects VALUES (100, 1, 'Core'), (101, 1, 'Web');
  INSERT INTO events VALUES
    (1, 1, 100, 10, 'ok', 1000, 'deploy'),
    (2, 1, 100, 11, 'error', 1050, 'crash'),
    (3, 1, 101, 10, 'ok', 1100, 'ship');
  INSERT INTO reactions VALUES (1, 2, 10, 'fire'), (2, 2, 11, 'eyes');
`);

const feed = getWorkspaceFeed(db, 1, { limit: 2, offset: 0 });
assert.equal(feed.totalMatching, 3);
assert.equal(feed.items.length, 2);
assert.equal(feed.items[0].id, 3);
assert.equal(feed.items[1].reactionCount, 2);

const sum = getWorkspaceSummary(db, 1, 1000);
assert.equal(sum.length, 2);
assert.equal(sum[0].projectName, "Core");
assert.equal(sum[0].errorCount, 1);
assert.equal(sum[0].distinctActors, 2);
console.log("smoke tests passed");
