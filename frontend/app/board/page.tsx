import BoardClient from "./BoardClient";
import { defaultBoardStation, type StationList } from "./defaultStation";
import { serverFetch, type StationBoard } from "@/lib/api";

// Prerendered with the default station's live board and refreshed in the background
// at most every 30s, so visitors see departures immediately instead of a blank page
// waiting on two sequential API calls. The client component keeps polling from there.
export const revalidate = 30;

export default async function BoardPage() {
  const stations = await serverFetch<StationList>("/stations", 30);
  const station = stations ? defaultBoardStation(stations.stations) : null;
  const board = station
    ? await serverFetch<StationBoard>(`/stations/${encodeURIComponent(station)}/board`, 30)
    : null;

  return <BoardClient initialStations={stations} initialBoard={board} />;
}
