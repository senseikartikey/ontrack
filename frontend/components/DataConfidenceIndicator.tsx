"use client";

import { useState } from "react";
import { type AnomalyType, type DataConfidence } from "@/lib/api";

const ANOMALY_LABELS: Record<AnomalyType, string> = {
  vanished_mid_route: "vanished mid-route",
  stale_timestamp: "stale timestamp",
};

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

// Small badge + optional expandable detail list, meant to sit as a secondary
// trust signal near the top of a line's dashboard section -- not a headline
// feature, but not buried either (see task brief: this is the project's
// differentiator against NJ Transit's own widely-distrusted live data).
//
// Display-only: the dashboard passes `data` from GET /lines/{line}/summary, which it
// already refreshes every 30s, so this badge no longer polls on its own. `undefined`
// means still loading; `null` means that section of the summary failed. The caller
// renders it with `key={lineCode}` so switching lines resets the expanded state.
export default function DataConfidenceIndicator({ data }: { data: DataConfidence | null | undefined }) {
  const [expanded, setExpanded] = useState(false);

  if (data === undefined) {
    return (
      <span className="font-mono text-xs text-[var(--text-muted)]">
        checking feed…
      </span>
    );
  }

  // A failed fetch here is deliberately quiet -- the dashboard's main sections
  // already surface a loud "can't reach the API" banner when the backend is down,
  // so a second one for this secondary signal would just be noise.
  if (data === null) {
    return (
      <span className="font-mono text-xs text-[var(--text-muted)]">
        feed confidence unavailable
      </span>
    );
  }

  const badge = BADGE_BY_STATUS[data.status];
  const canExpand = data.status === "issues_detected" && data.recent_anomalies.length > 0;

  return (
    <div className="font-mono text-xs">
      <button
        type="button"
        onClick={() => canExpand && setExpanded((e) => !e)}
        aria-expanded={canExpand ? expanded : undefined}
        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border transition-colors"
        style={{
          borderColor: `${badge.color}55`,
          background: `${badge.color}18`,
          color: badge.color,
          cursor: canExpand ? "pointer" : "default",
        }}
        title={data.message}
      >
        <span className="inline-block w-1.5 h-1.5 rounded-full" style={{ background: badge.color }} />
        {badge.label}
        {canExpand && <span className="text-[var(--text-muted)]">{expanded ? " ▲" : " ▼"}</span>}
      </button>

      {expanded && data.status === "issues_detected" && (
        <div className="mt-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3 max-w-md">
          <p className="text-[var(--text-secondary)] normal-case leading-relaxed mb-2">
            {data.message}
          </p>
          <ul className="space-y-1.5">
            {data.recent_anomalies.map((a, i) => (
              <li key={`${a.trip_id}-${a.detected_at}-${i}`} className="text-[var(--text-muted)] normal-case">
                <span className="text-[var(--text-secondary)]">{formatTime(a.detected_at)}</span>{" "}
                · trip <span className="text-[var(--text-secondary)]">{a.trip_id}</span> ·{" "}
                {ANOMALY_LABELS[a.anomaly_type] ?? a.anomaly_type}
                {a.detail ? <> — {a.detail}</> : null}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

const BADGE_BY_STATUS: Record<DataConfidence["status"], { label: string; color: string }> = {
  // Neutral, not alarming -- this is currently production's real, honest steady
  // state (see task brief: an ongoing NJT-side feed outage), not an error.
  //
  // Plain-language rider-facing labels (2026-08-02 jargon pass) -- the underlying
  // three-state status/logic and the expandable anomaly detail below are unchanged,
  // only this display text. `title={data.message}` above still carries the fuller
  // technical wording on hover for anyone who wants it.
  unknown: { label: "live data currently unavailable", color: "var(--text-muted)" },
  ok: { label: "live data looks good", color: "var(--status-good)" },
  issues_detected: { label: "live data has had some hiccups", color: "var(--status-warning)" },
};
