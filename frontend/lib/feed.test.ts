import assert from "node:assert/strict";
import { test } from "node:test";
import { emptyLiveMessage } from "./feed.ts";

const QUIET = "quiet window";
const minutesAgo = (m: number) => new Date(Date.now() - m * 60_000).toISOString();

test("a fresh feed keeps the quiet-window wording", () => {
  assert.equal(emptyLiveMessage(minutesAgo(3), QUIET), QUIET);
});

test("a stale feed says how far behind it is", () => {
  const message = emptyLiveMessage(minutesAgo(158), QUIET);
  assert.match(message, /last updated 2 h 38 min ago/);
  assert.notEqual(message, QUIET);
});

test("minutes only under an hour, whole hours without a remainder", () => {
  assert.match(emptyLiveMessage(minutesAgo(40), QUIET), /updated 40 min ago/);
  assert.match(emptyLiveMessage(minutesAgo(120), QUIET), /updated 2 h ago/);
});

test("no data ever collected is said plainly", () => {
  assert.match(emptyLiveMessage(null, QUIET), /No live data has been collected yet/);
});

test("an older backend without the field falls back to the quiet wording", () => {
  assert.equal(emptyLiveMessage(undefined, QUIET), QUIET);
});
