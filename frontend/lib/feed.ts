// Live endpoints return an empty list both when nothing is running (a quiet window)
// and when the ingestion feed itself has fallen behind. When a list is empty the
// backend adds `feed_updated_at` -- the last time anything was collected -- so the
// UI can say which of the two it is instead of always blaming a quiet window.

// The feed is polled every few minutes; past this, an empty list means the feed is
// behind rather than that no trains are running.
const STALE_AFTER_MS = 15 * 60 * 1000;

function formatAge(ms: number): string {
  const minutes = Math.round(ms / 60_000);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`;
}

/**
 * The sentence to show for an empty live list. Returns `quietText` when the feed is
 * fresh (so "no trains" really is a quiet window), and a "feed is behind" note with
 * the feed's age when it isn't.
 */
export function emptyLiveMessage(feedUpdatedAt: string | null | undefined, quietText: string): string {
  if (feedUpdatedAt === undefined) return quietText; // older backend: no signal either way
  if (feedUpdatedAt === null) {
    return "No live data has been collected yet, so there's nothing current to show.";
  }
  const age = Date.now() - new Date(feedUpdatedAt).getTime();
  if (age <= STALE_AFTER_MS) return quietText;
  return `The live feed was last updated ${formatAge(age)} ago and is behind, so there's nothing current to show. It refreshes every few minutes; check back shortly.`;
}
