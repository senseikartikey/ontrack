import type { StationBoard } from "@/lib/api";

// How many live-reporting stations the landing-page hero samples to find a busy one.
export const CANDIDATE_SAMPLE_SIZE = 8;

export type HeroPick =
  | { kind: "empty"; feedUpdatedAt?: string | null }
  | { kind: "ready"; stations: string[]; selected: string; board: StationBoard | null };

/**
 * Picks the hero's default station: samples the first few live-reporting stations
 * (alphabetically) and takes whichever has the most upcoming departures. Keeps that
 * station's board, so the caller can show it straight away instead of fetching it a
 * second time. Shared by the server render and the client fallback so both agree.
 */
export async function pickHeroStation(
  stationList: { stations: string[]; feed_updated_at?: string | null },
  getBoard: (station: string) => Promise<StationBoard | null>
): Promise<HeroPick> {
  if (stationList.stations.length === 0) {
    return { kind: "empty", feedUpdatedAt: stationList.feed_updated_at };
  }
  const sorted = [...stationList.stations].sort();
  const candidates = sorted.slice(0, CANDIDATE_SAMPLE_SIZE);
  const boards = await Promise.all(candidates.map((s) => getBoard(s).catch(() => null)));

  let best = 0;
  boards.forEach((board, i) => {
    if ((board?.departures.length ?? 0) > (boards[best]?.departures.length ?? 0)) best = i;
  });
  return { kind: "ready", stations: sorted, selected: candidates[best], board: boards[best] };
}
