import { useSyncExternalStore } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { KIND_LABELS, SEVERITY_LABELS, formatMs, formatUtc, lastKnown, statusText } from "../diagnostics";
import type { Diagnostics } from "../api-schema";
import type { DiagState } from "../diagnostics";
import { requestLog } from "../requestLog";
import { DataQualityCard } from "./DataQualityCard";
import { AnimatedNumber } from "../motion";

const number = new Intl.NumberFormat("en-US");
const clock = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "UTC" });

const COUNTERS: { key: keyof Diagnostics["counters"]; label: string; tone: "neutral" | "warning" | "error" }[] = [
  { key: "requests", label: "Requests", tone: "neutral" },
  { key: "failed_requests", label: "Failed requests", tone: "error" },
  { key: "retries", label: "Retries", tone: "warning" },
  { key: "retries_recovered", label: "Recovered by retry", tone: "warning" },
  { key: "pool_busy", label: "Pool busy", tone: "error" },
  { key: "db_unavailable", label: "Database unavailable", tone: "error" },
  { key: "server_error", label: "Server errors", tone: "error" },
];

function StatusBanner({ state }: { state: DiagState }) {
  const { tone, title, detail } = statusText(state);
  const data = lastKnown(state);
  return (
    <section className={`diag-banner diag-${tone}`} role="status" aria-live="polite" aria-label="Overall status">
      <span className="diag-banner-dot" aria-hidden="true" />
      <div className="diag-banner-text">
        <div className="diag-banner-title">{title}</div>
        <div className="diag-banner-detail">{detail}</div>
      </div>
      {data && (
        <div className="diag-banner-meta">
          <div>{state.kind === "unreachable" ? "Last successful check" : "Checked"}</div>
          <strong>{formatUtc(data.checked_at)}</strong>
          <div>API up since {formatUtc(data.started_at)}</div>
        </div>
      )}
    </section>
  );
}

function DatabaseCard({ data }: { data: Diagnostics }) {
  const db = data.database;
  return (
    <section className="card" aria-label="Database">
      <header className="card-header">
        <h2>Database</h2>
        <span className={`sev ${db.ok ? "sev-ok" : "sev-error"}`}>{db.ok ? "Reachable" : "Unreachable"}</span>
      </header>
      <dl className="diag-facts">
        <div>
          <dt>Latency</dt>
          <dd>{db.latency_ms === null ? "-" : formatMs(db.latency_ms)}</dd>
        </div>
        <div className="diag-facts-wide">
          <dt>Error</dt>
          <dd className={db.error ? "diag-error-text" : undefined}>{db.error ?? "None"}</dd>
        </div>
        <div className="diag-facts-wide">
          <dt>Daily rollup</dt>
          <dd className={data.rollup.ok ? undefined : "diag-error-text"}>{data.rollup.message}</dd>
        </div>
        <div className="diag-facts-wide">
          <dt>Full rollup check</dt>
          <dd className={data.rollup.mismatched_days.length > 0 ? "diag-error-text" : undefined}>
            {data.rollup.reconciled_at === null
              ? "Not run yet"
              : `${formatUtc(data.rollup.reconciled_at)}: ${number.format(data.rollup.days_checked)} days compared, ${number.format(data.rollup.mismatched_days.length)} mismatched`}
          </dd>
        </div>
      </dl>
    </section>
  );
}

function PoolCard({ data }: { data: Diagnostics }) {
  const p = data.pool;
  const inUse = Math.max(p.size - p.available, 0);
  const pct = p.max_size > 0 ? Math.min((inUse / p.max_size) * 100, 100) : 0;
  return (
    <section className="card" aria-label="Connection pool">
      <header className="card-header">
        <h2>Connection pool</h2>
        <span className={`sev ${p.waiting > 0 ? "sev-warning" : "sev-ok"}`}>
          {p.waiting > 0 ? `${p.waiting} waiting` : "No waiters"}
        </span>
      </header>
      <div className="diag-meter" role="img" aria-label={`${inUse} of ${p.max_size} connections in use`}>
        <span style={{ width: `${pct}%` }} />
      </div>
      <dl className="diag-facts">
        <div>
          <dt>In use</dt>
          <dd>
            {inUse} / {p.max_size}
          </dd>
        </div>
        <div>
          <dt>Open</dt>
          <dd>{p.size}</dd>
        </div>
        <div>
          <dt>Idle</dt>
          <dd>{p.available}</dd>
        </div>
        <div>
          <dt>Waiting</dt>
          <dd>{p.waiting}</dd>
        </div>
        <div>
          <dt>Timeout</dt>
          <dd>{p.timeout_seconds} s</dd>
        </div>
      </dl>
      <PoolHistory data={data} />
    </section>
  );
}

function PoolHistory({ data }: { data: Diagnostics }) {
  const rows = data.pool_history.map((m) => ({ ...m, time: clock.format(new Date(m.at)) }));
  const endpoints = data.pool_endpoints;
  return (
    <div className="pool-usage">
      <h3 className="pool-usage-title">
        Recent usage <span className="card-hint">PEAK CONNECTIONS PER MINUTE, LAST 3 HOURS, UTC</span>
      </h3>
      {rows.length === 0 ? (
        <p className="empty">No database requests yet.</p>
      ) : (
        <div className="pool-chart">
          <ResponsiveContainer width="100%" height={160}>
            <BarChart data={rows} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="time" tick={{ fontSize: 11 }} minTickGap={32} />
              <YAxis allowDecimals={false} domain={[0, data.pool.max_size]} tick={{ fontSize: 11 }} />
              <Tooltip
                formatter={(value, name) => [value, name === "peak_in_use" ? "Peak in use" : "Connections served"]}
                labelFormatter={(label) => `${label} UTC`}
              />
              <ReferenceLine y={data.pool.max_size} stroke="#d97706" strokeDasharray="4 4" label={{ value: "limit", fontSize: 11, fill: "#d97706", position: "insideTopRight" }} />
              <Bar dataKey="peak_in_use" fill="#0f766e" radius={[3, 3, 0, 0]} maxBarSize={28} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
      {endpoints.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>What used a connection</th>
                <th>Endpoint</th>
                <th className="num">Connections</th>
                <th className="num">Avg held</th>
                <th className="num">Longest</th>
                <th>Last used</th>
              </tr>
            </thead>
            <tbody>
              {endpoints.map((e) => (
                <tr key={e.path}>
                  <td className="strong">{e.purpose}</td>
                  <td className="diag-path">{e.path}</td>
                  <td className="num">{number.format(e.connections)}</td>
                  <td className="num">{formatMs(e.avg_hold_ms)}</td>
                  <td className="num">{formatMs(e.max_hold_ms)}</td>
                  <td>{formatUtc(e.last_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Counters({ data }: { data: Diagnostics }) {
  return (
    <section className="diag-counters" aria-label="Counters since API start">
      {COUNTERS.map((c, i) => {
        const value = data.counters[c.key];
        return (
          <div
            key={c.key}
            className={`diag-counter${value > 0 ? ` diag-counter-${c.tone}` : ""}`}
            style={{ ["--i" as string]: i }}
          >
            <span className="kpi-label">{c.label}</span>
            <span className="diag-counter-value">
              <AnimatedNumber text={number.format(value)} />
            </span>
          </div>
        );
      })}
    </section>
  );
}

function EventsTable({ data }: { data: Diagnostics }) {
  return (
    <section className="card" aria-label="Server events">
      <header className="card-header">
        <h2>
          Server events <span className="card-hint">NEWEST FIRST</span>
        </h2>
        <span className="muted">Times in UTC</span>
      </header>
      {data.events.length === 0 ? (
        <p className="empty">No retries or failures recorded since the API started.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Severity</th>
                <th>Kind</th>
                <th>Path</th>
                <th>Message</th>
              </tr>
            </thead>
            <tbody>
              {data.events.map((e) => (
                <tr key={e.id} className={`event-${e.severity}`}>
                  <td>{formatUtc(e.at)}</td>
                  <td>
                    <span className={`sev sev-${e.severity}`}>{SEVERITY_LABELS[e.severity]}</span>
                  </td>
                  <td className="strong">{KIND_LABELS[e.kind]}</td>
                  <td className="diag-path" title={e.path ?? undefined}>
                    {e.path ?? "-"}
                  </td>
                  <td className="diag-message">{e.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function BrowserRequests() {
  const failures = useSyncExternalStore(requestLog.subscribe, requestLog.list);
  return (
    <section className="card" aria-label="Requests from this browser">
      <header className="card-header">
        <h2>
          Requests from this browser <span className="card-hint">FAILED ONLY</span>
        </h2>
        <button type="button" className="button button-quiet" onClick={requestLog.clear} disabled={!failures.length}>
          Clear
        </button>
      </header>
      {failures.length === 0 ? (
        <p className="empty">No failed dashboard requests since this page was opened.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Status</th>
                <th>Path</th>
                <th>Message</th>
                <th className="num">Retry after</th>
              </tr>
            </thead>
            <tbody>
              {failures.map((f) => (
                <tr key={f.id} className="event-error">
                  <td>{formatUtc(f.at)}</td>
                  <td>
                    <span className="sev sev-error">{f.status === null ? "Network" : f.status}</span>
                  </td>
                  <td className="diag-path" title={f.path}>
                    {f.path}
                  </td>
                  <td className="diag-message">{f.message}</td>
                  <td className="num">{f.retryAfter ? (/^\d+$/.test(f.retryAfter) ? `${f.retryAfter} s` : f.retryAfter) : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function DiagnosticsView({ state }: { state: DiagState }) {
  const data = lastKnown(state);
  return (
    <>
      <StatusBanner state={state} />
      {state.kind === "loading" && <div className="skeleton chart-skeleton" />}
      {data && (
        <div className={state.kind === "unreachable" ? "diag-stale" : undefined}>
          <div className="diag-stack">
            <DatabaseCard data={data} />
            <PoolCard data={data} />
            <Counters data={data} />
            <EventsTable data={data} />
          </div>
        </div>
      )}
      <DataQualityCard report={state.kind === "loading" ? undefined : (data?.data_quality ?? null)} />
      <BrowserRequests />
    </>
  );
}
