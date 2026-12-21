import DashboardClient from "./DashboardClient";
import { serverFetch, type Line, type LineSummary } from "@/lib/api";

// Prerendered with real data and refreshed in the background at most every 30s
// (the backend's live data only changes on the ~5-minute ingest), so visitors get a
// filled-in page straight from Vercel's cache instead of a blank one that waits on
// the API. The client component keeps polling from there.
export const revalidate = 30;

export default async function DashboardPage() {
  const linesResponse = await serverFetch<{ lines: Line[] }>("/lines", 3600);
  const lines = linesResponse?.lines ?? [];
  const first = lines[0]?.code;
  const summary = first
    ? await serverFetch<LineSummary>(`/lines/${encodeURIComponent(first)}/summary`, 30)
    : null;

  return <DashboardClient initialLines={lines} initialSummary={summary} />;
}
