import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { OUTCOME_COLORS, OUTCOME_LABELS, OUTCOME_TEXT } from "../types";
import type { CallRow, Filters } from "../types";

const PAGE = 25;

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
  });
}

export function CallFeed({ filters }: { filters: Filters }) {
  const [rows, setRows] = useState<CallRow[] | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const moreRequest = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    moreRequest.current?.abort();
    setLoadingMore(false);
    setError(null);
    api
      .calls(filters, PAGE, undefined, controller.signal)
      .then((data) => {
        setRows(data);
        setHasMore(data.length === PAGE);
      })
      .catch((e: Error) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => {
      controller.abort();
      moreRequest.current?.abort();
    };
  }, [filters]);

  const loadMore = () => {
    if (!rows || rows.length === 0) return;
    const last = rows[rows.length - 1];
    const controller = new AbortController();
    moreRequest.current = controller;
    setLoadingMore(true);
    api
      .calls(filters, PAGE, { before: last.started_at, beforeId: last.call_id }, controller.signal)
      .then((data) => {
        setRows((prev) => [...(prev ?? []), ...data]);
        setHasMore(data.length === PAGE);
        setLoadingMore(false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        setLoadingMore(false);
      });
  };

  return (
    <section className="card" id="calls" aria-label="Recent calls">
      <header className="card-header">
        <h2>Recent calls</h2>
        <span className="muted">Times in UTC</span>
      </header>
      {error ? (
        <p className="error" role="alert">{error}</p>
      ) : rows === null ? (
        <div className="skeleton chart-skeleton" />
      ) : rows.length === 0 ? (
        <p className="empty">No calls match these filters.</p>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Source</th>
                  <th>Office</th>
                  <th>Outcome</th>
                  <th className="num">Duration</th>
                  <th className="num">Revenue</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.call_id}>
                    <td>{formatTime(r.started_at)}</td>
                    <td>
                      {r.source}
                      {r.is_pseudo && <span className="tag-pseudo">Pseudo</span>}
                    </td>
                    <td>{r.office}</td>
                    <td>
                      <span
                        className="outcome-chip"
                        style={{ background: `${OUTCOME_COLORS[r.outcome]}29`, color: OUTCOME_TEXT[r.outcome] }}
                      >
                        {OUTCOME_LABELS[r.outcome]}
                      </span>
                    </td>
                    <td className="num">{formatDuration(r.duration_seconds)}</td>
                    <td className="num strong">{r.revenue ? `$${r.revenue.toFixed(0)}` : "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {hasMore && (
            <button type="button" className="button load-more" onClick={loadMore} disabled={loadingMore}>
              {loadingMore ? "Loading..." : "Load more"}
            </button>
          )}
        </>
      )}
    </section>
  );
}
