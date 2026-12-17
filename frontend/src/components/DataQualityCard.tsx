import { useEffect, useState } from "react";
import { api } from "../api";
import { formatUtc } from "../diagnostics";
import type { DataQuality, QualityCheck } from "../types";

const number = new Intl.NumberFormat("en-US");
const FLAG_LABELS: Record<string, string> = {
  missing_campaign: "No marketing source",
  answered_no_outcome: "Answered but no outcome",
};

function share(rows: number, total: number): string {
  if (total === 0) return "0%";
  const value = (rows / total) * 100;
  return `${value < 0.1 && rows > 0 ? "<0.1" : value.toFixed(1)}%`;
}

function level(check: QualityCheck): "ok" | "warning" | "error" | "info" {
  if (check.severity === "info") return "info";
  return check.rows === 0 ? "ok" : check.severity;
}

const LEVEL_TEXT = { ok: "Clean", warning: "Review", error: "Problem", info: "" } as const;

export function DataQualityCard() {
  const [report, setReport] = useState<DataQuality | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api
      .dataQuality(controller.signal)
      .then(setReport)
      .catch((e: Error) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => controller.abort();
  }, []);

  const loadedAt = report?.checks[0]?.loaded_at ?? null;
  const worst = [...(report?.by_source ?? [])].filter((s) => s.flagged > 0);
  const maxRate = Math.max(0.001, ...worst.map((s) => s.flagged / s.calls));

  return (
    <section className="card" aria-label="Data quality of the last load">
      <header className="card-header">
        <h2>Data quality of the last load</h2>
        {loadedAt && <span className="muted">Loaded {formatUtc(loadedAt)}</span>}
      </header>
      {error && <p className="error">{error}</p>}
      {!report && !error && <div className="skeleton chart-skeleton" />}
      {report && report.checks.length === 0 && (
        <p className="empty">No audit yet. It is written each time the raw data is loaded; run the load again to create it.</p>
      )}
      {report && report.checks.length > 0 && (
        <>
          <p className="insight-question">
            Written during the raw-to-production load: what was read, what was dropped as duplicate, and how many loaded rows need attention.
          </p>
          <table className="quality-table">
            <thead>
              <tr>
                <th>Check</th>
                <th>Rows</th>
                <th>Share</th>
                <th>Status</th>
                <th>What it means</th>
              </tr>
            </thead>
            <tbody>
              {report.checks.map((c) => {
                const l = level(c);
                return (
                  <tr key={c.check_name}>
                    <td>{c.label}</td>
                    <td>{number.format(c.rows)}</td>
                    <td>{c.severity === "info" ? "" : share(c.rows, c.total)}</td>
                    <td>{l !== "info" && <span className={`sev sev-${l === "ok" ? "ok" : l}`}>{LEVEL_TEXT[l]}</span>}</td>
                    <td className="muted">{c.detail}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <h3 className="quality-sub">Rows with a load-time flag, by marketing source</h3>
          {worst.length === 0 ? (
            <p className="empty">No loaded rows carry a missing-campaign or no-outcome flag.</p>
          ) : (
            <ul className="stage-bars">
              {worst.map((s) => (
                <li key={s.source_id}>
                  <span className="stage-label">{s.source}</span>
                  <span className="stage-track">
                    <span style={{ width: `${((s.flagged / s.calls) / maxRate) * 100}%`, background: "#f59e0b" }} />
                  </span>
                  <span className="stage-value">
                    {number.format(s.flagged)} of {number.format(s.calls)} <em>{share(s.flagged, s.calls)}</em>
                  </span>
                </li>
              ))}
            </ul>
          )}
          {report.flags.length > 0 && (
            <p className="insight-legend">
              Flag types: {report.flags.map((f) => `${FLAG_LABELS[f.flag] ?? f.flag} (${number.format(f.rows)})`).join(", ")}
            </p>
          )}
        </>
      )}
    </section>
  );
}
