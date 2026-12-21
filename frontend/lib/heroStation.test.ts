import assert from "node:assert/strict";
import { test } from "node:test";
import type { StationBoard } from "./api.ts";
import { CANDIDATE_SAMPLE_SIZE, pickHeroStation } from "./heroStation.ts";

function board(station: string, departures: number): StationBoard {
  return {
    station,
    as_of: "2026-12-20T00:00:00Z",
    departures: Array.from({ length: departures }, () => ({}) as StationBoard["departures"][number]),
  };
}

test("picks the busiest sampled station and keeps its board", async () => {
  const counts: Record<string, number> = { Hoboken: 2, "Newark Penn Station": 7, Trenton: 4 };
  const fetched: string[] = [];
  const pick = await pickHeroStation({ stations: ["Trenton", "Newark Penn Station", "Hoboken"] }, async (s) => {
    fetched.push(s);
    return board(s, counts[s]);
  });

  assert.equal(pick.kind, "ready");
  if (pick.kind !== "ready") return;
  assert.equal(pick.selected, "Newark Penn Station");
  assert.equal(pick.board?.departures.length, 7);
  assert.deepEqual(pick.stations, ["Hoboken", "Newark Penn Station", "Trenton"]);
  assert.equal(fetched.length, 3); // each board fetched once, none again for the winner
});

test("samples only the first few stations alphabetically", async () => {
  const stations = Array.from({ length: 20 }, (_, i) => `Station ${String(i).padStart(2, "0")}`);
  const fetched: string[] = [];
  await pickHeroStation({ stations }, async (s) => {
    fetched.push(s);
    return board(s, 1);
  });
  assert.equal(fetched.length, CANDIDATE_SAMPLE_SIZE);
  assert.deepEqual(fetched, stations.slice(0, CANDIDATE_SAMPLE_SIZE));
});

test("a failed board counts as empty instead of breaking the pick", async () => {
  const pick = await pickHeroStation({ stations: ["A", "B"] }, async (s) => {
    if (s === "A") throw new Error("network");
    return board(s, 1);
  });
  assert.equal(pick.kind === "ready" && pick.selected, "B");
});

test("no stations reporting returns the empty state with the feed age", async () => {
  const pick = await pickHeroStation({ stations: [], feed_updated_at: "2026-12-20T00:00:00Z" }, async () => null);
  assert.deepEqual(pick, { kind: "empty", feedUpdatedAt: "2026-12-20T00:00:00Z" });
});
