export type StationList = { stations: string[]; feed_updated_at?: string | null };

// The board opens on Newark Penn when it's reporting (the busiest hub), otherwise on
// the first station in the list. Shared by the server page and the client component
// so both agree on which board was prerendered.
export function defaultBoardStation(stations: string[]): string | null {
  if (stations.length === 0) return null;
  return stations.find((s) => s.toLowerCase().includes("newark penn")) ?? stations[0];
}
