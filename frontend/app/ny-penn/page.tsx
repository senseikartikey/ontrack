"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  getPredictedTracks,
  type PredictedTrackDeparture,
  type PredictedTracks,
} from "@/lib/api";
import ThemeToggle from "@/components/ThemeToggle";
import { cleanDestination, describeTrackCall, measuredRate } from "@/lib/trackCall";

// New York Penn Station only: it is Amtrak-dispatched and NJ Transit's board
// posts a track there only ~10 minutes before departure. Hardcoded rather than a
// station picker -- deliberately NY-Penn-only per project scope.
const STATION_CODE = "NY";
const STATION_LABEL = "New York Penn Station";

// Signal calls change as trains reach their platform circuits, and ingest writes
// every 5 minutes; 30s matches the live board and the backend's cache TTL.
const REFRESH_INTERVAL_MS = 30_000;

// History calls keep the colour-on-the-number convention by confidence tier.
const HISTORY_COLOR: Record<"high" | "medium" | "low", string> = {
  high: "var(--status-good)",
  medium: "var(--status-warning)",
  low: "var(--status-critical)",
};

function formatScheduledTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function TrackCell({
  dep,
  accuracy,
}: {
  dep: PredictedTrackDeparture;
  accuracy: PredictedTracks["accuracy"];
}) {
  const view = describeTrackCall(dep, accuracy);

  if (view.kind === "none") {
    return <span className="font-mono text-xs text-[var(--text-muted)]">{view.label}</span>;
  }

  // Posted: plain and unmarked -- it's the official value. Signal: solid accent
  // chip. History: outlined in its confidence colour, with "*" for "estimate".
  const color =
    view.kind === "posted"
      ? "var(--text-primary)"
      : view.kind === "signal"
        ? "var(--accent)"
        : HISTORY_COLOR[view.confidence ?? "low"];

  return (
    <span className="inline-flex items-center gap-2" title={view.title}>
      <span
        className={`inline-flex items-center font-mono text-sm font-bold px-2 py-0.5 rounded ${
          view.kind === "posted" ? "" : "border"
        }`}
        style={{ borderColor: color, color }}
      >
        {view.track}
        {view.kind === "history" && (
          <span aria-hidden="true" className="ml-0.5">
            *
          </span>
        )}
      </span>
      <span
        className="font-mono text-[10px] uppercase tracking-wide whitespace-nowrap"
        style={{ color: view.kind === "posted" ? "var(--text-muted)" : color }}
      >
        {view.label}
      </span>
    </span>
  );
}

function AccuracyLine({ accuracy }: { accuracy: PredictedTracks["accuracy"] }) {
  const signal = accuracy.signal;
  const signalRate = measuredRate(signal);
  const historyRate = measuredRate(accuracy.history);
  if (!signal || !signalRate) {
    return (
      <p className="font-mono text-xs text-[var(--text-muted)]">
        Live signal accuracy is still being measured against posted tracks.
      </p>
    );
  }
  const coverage = signal.departures ? Math.round((signal.calls / signal.departures) * 100) : 0;
  return (
    <p className="font-mono text-xs text-[var(--text-secondary)]">
      Last {signal.window_days} days: live signal calls were{" "}
      <span className="text-[var(--text-primary)] font-semibold">{signalRate}</span> on{" "}
      {coverage}% of departures
      {signal.median_lead_minutes !== null &&
        `, a median ${Math.round(signal.median_lead_minutes)} min before departure`}
      {historyRate && ` · usual-track calls were ${historyRate}`}.
    </p>
  );
}

export default function NyPennPage() {
  const [data, setData] = useState<PredictedTracks | null>(null);
  const [error, setError] = useState(false);
  const [disclaimerExpanded, setDisclaimerExpanded] = useState(false);

  useEffect(() => {
    let cancelled = false;

    function load() {
      getPredictedTracks(STATION_CODE)
        .then((result) => {
          if (!cancelled) {
            setData(result);
            setError(false);
          }
        })
        .catch(() => {
          if (!cancelled) setError(true);
        });
    }

    load();
    const interval = setInterval(load, REFRESH_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  return (
    <div className="flex-1 flex flex-col">
      <header className="border-b border-[var(--border)]">
        <div className="max-w-5xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-6">
            <Link href="/" className="font-display font-bold text-lg tracking-tight">
              OnTrack
            </Link>
            <nav className="flex flex-wrap items-center gap-4 font-mono text-xs">
              <Link
                href="/dashboard"
                className="text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors"
              >
                Line dashboard
              </Link>
              <Link
                href="/board"
                className="text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors"
              >
                Live board
              </Link>
              <Link
                href="/hub"
                className="text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors"
              >
                Transfers
              </Link>
              <span className="text-[var(--text-primary)] border-b border-[var(--accent)] pb-0.5">
                NY Penn tracks
              </span>
            </nav>
          </div>
          <ThemeToggle />
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-6 py-10 w-full flex-1">
        <div className="mb-6">
          <h1 className="font-display font-bold text-2xl tracking-tight">
            {STATION_LABEL} — tracks before the board
          </h1>
          <p className="text-[var(--text-secondary)] text-sm mt-1 max-w-xl">
            NJ Transit posts a NY Penn track about 10 minutes before departure. A
            train set usually reaches its platform 20–30 minutes earlier, and NJ
            Transit&apos;s live vehicle feed reports the signal circuit it is
            standing on — that is the <span className="text-[var(--accent)]">live signal</span>{" "}
            call. Trains not on a platform yet show their usual recent track,
            which is a much weaker guess.
          </p>
        </div>

        {error && (
          <p className="font-mono text-sm text-[var(--status-warning)] mb-6">
            We can&apos;t reach live data right now. Please check back in a moment.
          </p>
        )}

        {/* Disclaimer -- one clear line up front, full backend-authored text
            available on demand. Same expand/collapse convention as the trip
            companion page's "why?" toggle, reused deliberately rather than
            inventing a new disclosure pattern. */}
        {!error && (
          <div className="mb-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-3 max-w-2xl">
            <p className="font-mono text-xs text-[var(--text-secondary)] leading-relaxed">
              <span className="text-[var(--status-warning)] font-semibold">
                Only a posted track is official.
              </span>{" "}
              <button
                type="button"
                onClick={() => setDisclaimerExpanded((e) => !e)}
                aria-expanded={disclaimerExpanded}
                className="text-[var(--accent)] hover:underline"
              >
                full disclaimer{disclaimerExpanded ? " ▲" : " ▼"}
              </button>
            </p>
            {disclaimerExpanded && data && (
              <p className="mt-2 text-[var(--text-secondary)] text-xs normal-case leading-relaxed">
                {data.disclaimer}
              </p>
            )}
          </div>
        )}

        {!error && data === null && (
          <p className="font-mono text-sm text-[var(--text-secondary)] mb-8">loading…</p>
        )}

        {!error && data !== null && (
          <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
            <div className="px-5 py-3 border-b border-[var(--border)] flex items-center justify-between flex-wrap gap-2">
              <h2 className="font-display font-semibold">Upcoming departures</h2>
              <span className="font-mono text-xs text-[var(--text-muted)]">
                next {data.window_hours}h · refreshes every {REFRESH_INTERVAL_MS / 1000}s
              </span>
            </div>
            <div className="px-5 py-2 border-b border-[var(--border)]">
              <AccuracyLine accuracy={data.accuracy} />
            </div>

            {data.departures.length === 0 && (
              <p className="px-5 py-8 text-[var(--text-secondary)] text-sm max-w-md">
                Nothing on file for {STATION_LABEL} in the next {data.window_hours}{" "}
                hours yet. This view depends on NJ Transit&apos;s train-schedule data
                having been polled ahead of time — check back soon.
              </p>
            )}

            {data.departures.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--text-muted)] font-mono text-xs">
                      <th className="px-5 py-2 font-normal">Train</th>
                      <th className="px-5 py-2 font-normal">Line</th>
                      <th className="px-5 py-2 font-normal">Destination</th>
                      <th className="px-5 py-2 font-normal">Scheduled</th>
                      <th className="px-5 py-2 font-normal">Track</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.departures.map((dep) => (
                      <tr
                        key={`${dep.train_id}-${dep.scheduled_time}`}
                        className="border-t border-[var(--border)]"
                      >
                        <td className="px-5 py-2 font-mono text-xs">{dep.train_id}</td>
                        {/* dep.line is NJT RailData's own free-text field, a
                            different identifier space than this app's line codes
                            (see lib/api.ts) -- shown as plain text, never colored
                            via colorForLine (it wouldn't match anything real). */}
                        <td className="px-5 py-2 text-[var(--text-secondary)]">
                          {dep.line ?? "—"}
                        </td>
                        <td className="px-5 py-2 text-[var(--text-secondary)]">
                          {cleanDestination(dep.destination) ?? "—"}
                        </td>
                        <td className="px-5 py-2 font-mono text-xs text-[var(--text-secondary)]">
                          {formatScheduledTime(dep.scheduled_time)}
                        </td>
                        <td className="px-5 py-2">
                          <TrackCell dep={dep} accuracy={data.accuracy} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        <p className="mt-6 font-mono text-xs text-[var(--text-muted)] max-w-2xl">
          Live signal calls use the NY Penn track codebook from{" "}
          <a
            href="https://github.com/jkatdare/BeatTheBoard"
            className="text-[var(--accent)] hover:underline"
          >
            BeatTheBoard
          </a>{" "}
          by jkatdare, used with permission and corrected daily against tracks NJ Transit
          actually posted.
        </p>
      </main>
    </div>
  );
}
