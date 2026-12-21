import assert from "node:assert/strict";
import { test } from "node:test";
import type { PredictedTrackDeparture, TrackMethodAccuracy } from "./api.ts";
import { cleanDestination, describeTrackCall, measuredRate } from "./trackCall.ts";

const base: PredictedTrackDeparture = {
  train_id: "3201",
  line: "No Jersey Coast",
  destination: "Long Branch",
  scheduled_time: "2026-12-20T22:05:00Z",
  track: null,
  source: null,
  posted_track: null,
  signal_track: null,
  signal_observed_at: null,
  predicted_track: null,
  confidence: "insufficient_data",
  basis: null,
  sample_size: 0,
  top_track_share: null,
};
const acc = (calls: number, hits: number): TrackMethodAccuracy => ({
  window_days: 14,
  departures: 300,
  calls,
  hits,
  hit_rate: calls ? hits / calls : null,
  median_lead_minutes: 27,
  computed_at: "2026-12-20T00:00:00Z",
});
const none = { signal: null, history: null };

test("a posted track is shown as posted", () => {
  const view = describeTrackCall({ ...base, track: "7", source: "posted", posted_track: "7" }, none);
  assert.equal(view.kind, "posted");
  assert.equal(view.track, "7");
});

test("a signal call carries its measured hit rate once there is one", () => {
  const dep = { ...base, track: "4", source: "signal" as const, signal_track: "4" };
  assert.equal(describeTrackCall(dep, none).label, "live signal");
  const view = describeTrackCall(dep, { signal: acc(200, 196), history: null });
  assert.equal(view.label, "live signal · 98% right");
  assert.match(view.title, /last 14 days/);
});

test("too few calls is no rate at all", () => {
  assert.equal(measuredRate(acc(5, 5)), null);
  assert.equal(measuredRate(acc(0, 0)), null);
});

test("a line/time history call says whose history it is", () => {
  const view = describeTrackCall(
    {
      ...base,
      track: "10",
      source: "history",
      predicted_track: "10",
      confidence: "low",
      basis: "line_time",
      sample_size: 24,
      top_track_share: 0.25,
    },
    none,
  );
  assert.equal(view.kind, "history");
  assert.equal(view.confidence, "low");
  assert.match(view.title, /No Jersey Coast trains around this time/);
});

test("no source is not yet known", () => {
  assert.equal(describeTrackCall(base, none).kind, "none");
});

test("destination entities are decoded", () => {
  assert.equal(cleanDestination("Long Branch -SEC &#9992"), "Long Branch -SEC ✈");
});
