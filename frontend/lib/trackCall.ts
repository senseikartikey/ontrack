import type { PredictedTrackDeparture, PredictedTracks, TrackMethodAccuracy } from "./api.ts";

export type TrackCallView = {
  track: string | null;
  kind: "posted" | "signal" | "history" | "none";
  label: string;
  title: string;
  // A history call's own confidence tier, for colouring; null otherwise.
  confidence: "high" | "medium" | "low" | null;
};

// "93% right" from a measured accuracy row, or null when there isn't one yet (or
// too few calls for the number to mean anything).
export const MIN_CALLS_FOR_RATE = 20;
export function measuredRate(accuracy: TrackMethodAccuracy | null): string | null {
  if (!accuracy || accuracy.hit_rate === null || accuracy.calls < MIN_CALLS_FOR_RATE) return null;
  return `${Math.round(accuracy.hit_rate * 100)}% right`;
}

export function describeTrackCall(
  dep: PredictedTrackDeparture,
  accuracy: PredictedTracks["accuracy"],
): TrackCallView {
  if (dep.source === "posted" && dep.track) {
    return {
      track: dep.track,
      kind: "posted",
      label: "posted",
      title: "Posted on NJ Transit's departure board.",
      confidence: null,
    };
  }
  if (dep.source === "signal" && dep.track) {
    const rate = measuredRate(accuracy.signal);
    const days = accuracy.signal?.window_days;
    return {
      track: dep.track,
      kind: "signal",
      label: rate ? `live signal · ${rate}` : "live signal",
      title:
        `The train set is standing on the signal circuit for track ${dep.track}, ` +
        "read from NJ Transit's live vehicle feed before the board posts it." +
        (rate && days ? ` Over the last ${days} days these calls were ${rate}.` : ""),
      confidence: null,
    };
  }
  if (dep.source === "history" && dep.track && dep.confidence !== "insufficient_data") {
    const share = dep.top_track_share !== null ? Math.round(dep.top_track_share * 100) : null;
    const lineName = dep.line ?? "same-line";
    const whose =
      dep.basis === "line_time"
        ? `${lineName} trains around this time`
        : dep.basis === "line"
          ? `${lineName} trains`
          : "this train";
    const rate = measuredRate(accuracy.history);
    return {
      track: dep.track,
      kind: "history",
      label: rate ? `usual track · ${rate}` : "usual track",
      title:
        `${dep.sample_size} recent departures of ${whose}` +
        (share !== null ? ` used track ${dep.track} ${share}% of the time.` : ".") +
        " Not a live reading.",
      confidence: dep.confidence,
    };
  }
  return { track: null, kind: "none", label: "not yet known", title: "", confidence: null };
}

// NJT's DESTINATION field arrives with HTML entities (e.g. "-SEC &#9992").
export function cleanDestination(value: string | null): string | null {
  if (value === null) return null;
  return value.replace(/&#(\d+);?/g, (_, code) => String.fromCodePoint(Number(code)));
}
