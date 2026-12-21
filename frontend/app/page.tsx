import LandingClient from "./LandingClient";
import { serverFetch, type StationBoard } from "@/lib/api";
import { pickHeroStation, type HeroPick } from "@/lib/heroStation";

// The hero's live board is worked out on the server (station list, a sample of boards,
// the busiest one) and the page is cached for up to 30s, so visitors see real
// departures in the first paint instead of three rounds of API calls after it.
export const revalidate = 30;

export default async function Home() {
  const stations = await serverFetch<{ stations: string[]; feed_updated_at?: string | null }>("/stations", 30);
  const heroInitial: HeroPick | null = stations
    ? await pickHeroStation(stations, (s) =>
        serverFetch<StationBoard>(`/stations/${encodeURIComponent(s)}/board`, 30)
      )
    : null;

  return <LandingClient heroInitial={heroInitial} />;
}
